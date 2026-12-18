"""Celery tasks for CSOJ LMS (LibreOffice headless DOCX/PPTX -> PDF with isolated profiles)."""

import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid

from celery import shared_task

from lms.services.storage import safe_resolve_private_path

logger = logging.getLogger(__name__)


def count_pdf_pages(pdf_abs_path):
    """Best-effort PDF page count without heavy external dependencies."""
    pdfinfo = shutil.which('pdfinfo')
    if pdfinfo:
        try:
            out = subprocess.check_output([pdfinfo, pdf_abs_path], timeout=15, stderr=subprocess.DEVNULL).decode('utf-8', errors='ignore')
            m = re.search(r'^Pages:\s+(\d+)', out, re.MULTILINE)
            if m:
                return int(m.group(1))
        except Exception:
            pass
    try:
        with open(pdf_abs_path, 'rb') as f:
            data = f.read()
        pages = len(re.findall(rb'/Type\s*/Page\b', data))
        return max(pages, 1) if data.startswith(b'%PDF') else 0
    except OSError:
        return 0


def convert_office_version_sync(version_id):
    """Synchronously convert a DOCX/PPTX ResourceVersion to PDF using an isolated LibreOffice profile."""
    from lms.models import ResourceVersion

    version = ResourceVersion.objects.filter(pk=version_id).first()
    if not version or not version.file_path:
        return {'ok': False, 'error': 'Không tìm thấy phiên bản tệp nguồn.'}

    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if not soffice:
        msg = (
            'Máy chủ chưa cài đặt LibreOffice (soffice). '
            'Vui lòng cài đặt: sudo apt-get install -y libreoffice-writer libreoffice-impress. '
            'Học sinh vẫn có thể tải tệp gốc.'
        )
        version.conversion_status = 'failed'
        version.conversion_error = msg
        version.save(update_fields=['conversion_status', 'conversion_error'])
        return {'ok': False, 'error': msg}

    version.conversion_status = 'processing'
    version.conversion_error = ''
    version.save(update_fields=['conversion_status', 'conversion_error'])

    src_abs = safe_resolve_private_path(version.file_path)
    out_dir_abs = os.path.dirname(src_abs)
    lo_profile_dir = tempfile.mkdtemp(prefix=f'lo_lms_{uuid.uuid4().hex[:8]}_')

    try:
        cmd = [
            soffice,
            '--headless',
            '--nologo',
            '--nofirststartwizard',
            f'-env:UserInstallation=file://{lo_profile_dir}',
            '--convert-to',
            'pdf',
            '--outdir',
            out_dir_abs,
            src_abs,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr or proc.stdout or f'LibreOffice exit code {proc.returncode}')

        stem = os.path.splitext(os.path.basename(src_abs))[0]
        pdf_abs = os.path.join(out_dir_abs, f'{stem}.pdf')
        if not os.path.isfile(pdf_abs):
            raise RuntimeError('LibreOffice chạy xong nhưng không tạo ra tệp PDF đích.')

        pdf_rel = os.path.join(os.path.dirname(version.file_path), f'{stem}.pdf')
        page_count = count_pdf_pages(pdf_abs)

        payload = dict(version.payload or {})
        payload['pdf_path'] = pdf_rel
        version.payload = payload
        version.page_count = page_count
        version.conversion_status = 'ready'
        version.conversion_error = ''
        version.save(update_fields=['payload', 'page_count', 'conversion_status', 'conversion_error'])
        return {'ok': True, 'pdf_path': pdf_rel, 'page_count': page_count}
    except Exception as exc:
        logger.exception('Failed to convert ResourceVersion #%s to PDF', version_id)
        version.conversion_status = 'failed'
        version.conversion_error = str(exc)[:1000]
        version.save(update_fields=['conversion_status', 'conversion_error'])
        return {'ok': False, 'error': str(exc)}
    finally:
        shutil.rmtree(lo_profile_dir, ignore_errors=True)


@shared_task(bind=True, name='lms.convert_office_to_pdf')
def convert_office_to_pdf_task(self, version_id):
    return convert_office_version_sync(version_id)


def enqueue_office_conversion(version):
    """Queue Celery conversion task, falling back gracefully if Celery broker is unreachable."""
    try:
        convert_office_to_pdf_task.delay(version.id)
        return True
    except Exception:
        logger.warning('Celery broker unavailable; running LibreOffice conversion inline for version #%s', version.id)
        convert_office_version_sync(version.id)
        return False


@shared_task(name='lms.finalize_expired_quiz_attempts')
def finalize_expired_quiz_attempts_task():
    from lms.services.scoring import finalize_expired_quiz_attempts
    return finalize_expired_quiz_attempts()
