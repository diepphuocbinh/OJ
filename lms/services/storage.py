"""Secure private file storage, zip-slip protection, and HTML AI manifest extraction."""

import json
import os
import posixpath
import re
import secrets
import shutil
import zipfile

from django.conf import settings
from django.core.exceptions import ValidationError


HTML_AI_ALLOWED_EXTS = {
    '.html', '.htm', '.css', '.js',
    '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp',
    '.json', '.mp3', '.wav', '.ogg',
    '.woff', '.woff2', '.ttf', '.txt',
}

DOC_ALLOWED_EXTS = {'.pdf', '.docx', '.pptx'}

ASSIGNMENT_ALLOWED_EXTS = {
    '.pdf', '.docx', '.pptx', '.xlsx', '.zip',
    '.py', '.cpp', '.c', '.h', '.java', '.js', '.html', '.css',
    '.txt', '.md', '.csv', '.json',
    '.png', '.jpg', '.jpeg', '.gif', '.webp',
}

MAX_HTML_AI_UPLOAD_BYTES = 25 * 1024 * 1024       # 25 MB compressed
MAX_HTML_AI_UNZIPPED_BYTES = 60 * 1024 * 1024     # 60 MB extracted (zip-bomb guard)
MAX_HTML_AI_FILE_COUNT = 300
MAX_DOC_UPLOAD_BYTES = 30 * 1024 * 1024           # 30 MB
MAX_ASSIGNMENT_UPLOAD_BYTES = 20 * 1024 * 1024    # 20 MB

MANIFEST_SCRIPT_RE = re.compile(
    r'<script[^>]+id=["\']csoj-manifest["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def get_private_storage_root():
    root = getattr(settings, 'LMS_PRIVATE_STORAGE_ROOT', None)
    if not root:
        media_root = getattr(settings, 'MEDIA_ROOT', os.path.join(settings.BASE_DIR, 'media'))
        root = os.path.join(os.path.dirname(os.path.abspath(media_root)), 'lms_private')
    os.makedirs(root, exist_ok=True)
    return os.path.abspath(root)


def safe_resolve_private_path(relative_path):
    """Resolve `relative_path` under LMS_PRIVATE_STORAGE_ROOT, rejecting any path traversal."""
    root = get_private_storage_root()
    norm = os.path.normpath(relative_path.lstrip('/'))
    full = os.path.abspath(os.path.join(root, norm))
    if not (full == root or full.startswith(root + os.sep)):
        raise ValidationError('Đường dẫn tệp không hợp lệ.')
    return full


def _sanitize_filename(name):
    base = os.path.basename(name or 'file')
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '_', base).strip('._')
    return cleaned[:120] or 'file'


def save_uploaded_private_file(uploaded_file, subdir, allowed_exts, max_bytes):
    """Validate extension & size, then store uploaded file under LMS_PRIVATE_STORAGE_ROOT."""
    orig_name = getattr(uploaded_file, 'name', 'upload')
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in allowed_exts:
        raise ValidationError(
            f'Định dạng "{ext or "(không có)"}" không được phép. '
            f'Các định dạng hợp lệ: {", ".join(sorted(allowed_exts))}.'
        )
    if uploaded_file.size and uploaded_file.size > max_bytes:
        mb = max_bytes // (1024 * 1024)
        raise ValidationError(f'Dung lượng tệp vượt quá giới hạn cho phép ({mb} MB).')

    token = secrets.token_hex(8)
    safe_name = _sanitize_filename(orig_name)
    rel_dir = os.path.join(subdir, token)
    abs_dir = safe_resolve_private_path(rel_dir)
    os.makedirs(abs_dir, exist_ok=True)

    rel_path = os.path.join(rel_dir, safe_name)
    abs_path = safe_resolve_private_path(rel_path)
    with open(abs_path, 'wb') as dst:
        for chunk in uploaded_file.chunks():
            dst.write(chunk)
    return rel_path, orig_name


def parse_manifest_from_html_text(html_text):
    """Extract optional JSON metadata from `<script type="application/json" id="csoj-manifest">`."""
    match = MANIFEST_SCRIPT_RE.search(html_text or '')
    if not match:
        return {}
    try:
        data = json.loads(match.group(1).strip())
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _validate_zip_member(info):
    """Prevent zip-slip, absolute paths, symlinks, and disallowed file extensions."""
    raw_name = info.filename
    if info.is_dir():
        return None

    # Reject symlinks (UNIX mode 0120000)
    unix_mode = (info.external_attr >> 16) & 0o170000
    if unix_mode == 0o120000:
        raise ValidationError(f'Gói .zip chứa symlink không được phép: {raw_name}')

    # Normalize POSIX slashes and reject traversal / absolute / Windows drive paths
    if '\\' in raw_name:
        raise ValidationError(f'Đường dẫn không hợp lệ trong gói .zip: {raw_name}')
    if raw_name.startswith('/') or re.match(r'^[A-Za-z]:', raw_name):
        raise ValidationError(f'Phát hiện đường dẫn tuyệt đối (zip-slip): {raw_name}')

    parts = [p for p in raw_name.split('/') if p]
    if any(p in ('..', '.') for p in parts):
        raise ValidationError(f'Phát hiện path traversal (zip-slip): {raw_name}')

    # Skip macOS metadata clutter
    if parts[0] == '__MACOSX' or parts[-1] == '.DS_Store' or parts[-1].startswith('._'):
        return None

    clean_rel = posixpath.normpath('/'.join(parts))
    if clean_rel.startswith('..') or clean_rel.startswith('/'):
        raise ValidationError(f'Phát hiện path traversal (zip-slip): {raw_name}')

    ext = os.path.splitext(clean_rel)[1].lower()
    if ext not in HTML_AI_ALLOWED_EXTS:
        raise ValidationError(
            f'Tệp "{clean_rel}" có phần mở rộng "{ext}" không được phép trong học liệu HTML+JS.'
        )
    return clean_rel


def save_html_ai_upload(uploaded_file, resource_id):
    """Validate and save a single .html file or .zip HTML+JS package into private storage.

    Returns:
        dict: {
            'package_dir': rel_dir,
            'entry_file': relative entry html inside package_dir,
            'original_filename': orig_name,
            'manifest': dict,
            'file_count': int,
        }
    """
    orig_name = getattr(uploaded_file, 'name', 'lesson.html')
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in ('.html', '.htm', '.zip'):
        raise ValidationError('Học liệu HTML+JS chỉ chấp nhận tệp .html, .htm hoặc gói .zip.')
    if uploaded_file.size and uploaded_file.size > MAX_HTML_AI_UPLOAD_BYTES:
        raise ValidationError('Dung lượng gói HTML+JS vượt quá giới hạn 25 MB.')

    token = secrets.token_hex(8)
    rel_dir = os.path.join('html_ai', f'res_{resource_id}', token)
    abs_dir = safe_resolve_private_path(rel_dir)
    os.makedirs(abs_dir, exist_ok=True)

    try:
        if ext in ('.html', '.htm'):
            content = uploaded_file.read()
            entry_name = 'index.html'
            target = safe_resolve_private_path(os.path.join(rel_dir, entry_name))
            with open(target, 'wb') as f:
                f.write(content)
            manifest = parse_manifest_from_html_text(content.decode('utf-8', errors='ignore'))
            return {
                'package_dir': rel_dir,
                'entry_file': entry_name,
                'original_filename': orig_name,
                'manifest': manifest,
                'file_count': 1,
            }

        # Handle .zip package safely
        uploaded_file.seek(0)
        if not zipfile.is_zipfile(uploaded_file):
            raise ValidationError('Tệp tải lên không phải là gói .zip hợp lệ.')
        uploaded_file.seek(0)

        extracted_files = []
        total_uncompressed = 0
        with zipfile.ZipFile(uploaded_file, 'r') as zf:
            infos = zf.infolist()
            for info in infos:
                clean_rel = _validate_zip_member(info)
                if not clean_rel:
                    continue
                if len(extracted_files) >= MAX_HTML_AI_FILE_COUNT:
                    raise ValidationError(f'Gói .zip chứa quá nhiều tệp (tối đa {MAX_HTML_AI_FILE_COUNT}).')
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_HTML_AI_UNZIPPED_BYTES:
                    raise ValidationError('Tổng dung lượng giải nén của gói .zip vượt quá giới hạn 60 MB.')

                dest_abs = safe_resolve_private_path(os.path.join(rel_dir, clean_rel))
                os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
                with zf.open(info, 'r') as src, open(dest_abs, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                extracted_files.append(clean_rel)

        if not extracted_files:
            raise ValidationError('Gói .zip rỗng hoặc không có tệp hợp lệ.')

        # Locate entry HTML (prefer root index.html, then single top-folder index.html, then first .html)
        html_files = [f for f in extracted_files if f.lower().endswith(('.html', '.htm'))]
        if not html_files:
            raise ValidationError('Gói .zip không chứa tệp .html nào.')

        entry_file = None
        for cand in html_files:
            if cand.lower() in ('index.html', 'index.htm'):
                entry_file = cand
                break
        if not entry_file:
            index_cands = [f for f in html_files if os.path.basename(f).lower() in ('index.html', 'index.htm')]
            if index_cands:
                entry_file = sorted(index_cands, key=lambda x: x.count('/'))[0]
            else:
                entry_file = sorted(html_files, key=lambda x: (x.count('/'), x))[0]

        # Extract manifest.json if present alongside entry_file or at package root, else inline script
        manifest = {}
        entry_dir = posixpath.dirname(entry_file)
        for m_cand in [posixpath.join(entry_dir, 'manifest.json') if entry_dir else 'manifest.json', 'manifest.json']:
            if m_cand in extracted_files:
                m_abs = safe_resolve_private_path(os.path.join(rel_dir, m_cand))
                try:
                    with open(m_abs, 'r', encoding='utf-8') as mf:
                        parsed = json.load(mf)
                        if isinstance(parsed, dict):
                            manifest = parsed
                            break
                except (ValueError, OSError):
                    pass
        if not manifest:
            entry_abs = safe_resolve_private_path(os.path.join(rel_dir, entry_file))
            with open(entry_abs, 'r', encoding='utf-8', errors='ignore') as ef:
                manifest = parse_manifest_from_html_text(ef.read())

        return {
            'package_dir': rel_dir,
            'entry_file': entry_file,
            'original_filename': orig_name,
            'manifest': manifest,
            'file_count': len(extracted_files),
        }
    except Exception:
        shutil.rmtree(abs_dir, ignore_errors=True)
        raise
