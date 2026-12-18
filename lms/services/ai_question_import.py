"""AI Prompt Generator -> Structured JSON Import (csoj_qbank_v1), plus Excel (.xlsx) & Word (.docx) importers."""

from decimal import Decimal, InvalidOperation
import io
import json
import re

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from lms.models import Question, Quiz, QuizQuestion, Resource, ResourceTag, Topic
from lms.models.quiz import compute_question_hash

SCHEMA_VERSION = 'csoj_qbank_v1'


def build_ai_question_prompt(
    *,
    mode='convert',
    subject=None,
    grade_level=0,
    topics=None,
    matrix_rows=None,
    allowed_types=None,
    extra_instructions='',
):
    """Generate a copy-ready prompt for ChatGPT/Gemini/Claude outputting strict `csoj_qbank_v1` JSON."""
    topics = list(topics or [])
    allowed_types = allowed_types or ['mcq', 'true_false', 'short_answer', 'essay']
    subject_label = f'{subject.name} ({subject.code})' if subject else 'Chung'
    grade_label = f'Khối {grade_level}' if grade_level else 'Chung / Đội tuyển'

    if topics:
        topic_lines = '\n'.join(f'  - "{t.code}": {t.name}' for t in topics)
    else:
        topic_lines = '  - "" (để trống nếu chưa phân chủ đề)'

    if mode == 'generate':
        matrix_lines = []
        for r in (matrix_rows or []):
            matrix_lines.append(
                f'  - Chủ đề: {r.get("topic_code") or "tự chọn"} | Mức độ: {r.get("cognitive_level", "NB")} '
                f'| Dạng: {r.get("question_type", "mcq")} | Số câu: {r.get("count", 1)} | Điểm/câu: {r.get("points", 1)}'
            )
        task_block = (
            'NHIỆM VỤ: Hãy SOẠN MỚI bộ câu hỏi kiểm tra chuẩn Chương trình GDPT 2018 (Việt Nam) '
            'đúng theo ma trận dưới đây:\n'
            + ('\n'.join(matrix_lines) if matrix_lines else '  - 4 câu mcq (NB/TH), 2 câu true_false (TH/VD), 2 câu short_answer (VD)')
        )
    else:
        task_block = (
            'NHIỆM VỤ: Hãy BÓC TÁCH VÀ SỐ HÓA toàn bộ câu hỏi từ tài liệu / đề thi / ảnh chụp tôi gửi kèm '
            'thành dữ liệu JSON có cấu trúc chuẩn xác (giữ nguyên nội dung, công thức toán học và mã nguồn).'
        )

    prompt = f"""Bạn là chuyên gia biên soạn đề thi chuẩn Chương trình GDPT 2018 và kỹ sư dữ liệu JSON cho hệ thống CSOJ LMS.

{task_block}

NGỮ CẢNH MÔN HỌC:
- Môn học: {subject_label}
- Khối lớp: {grade_label}
- Các dạng câu hỏi được phép: {", ".join(allowed_types)}
- Danh sách mã chủ đề (topic_code) hợp lệ trong hệ thống (ưu tiên gắn đúng mã):
{topic_lines}
{("- Ghi chú bổ sung của giáo viên: " + extra_instructions) if extra_instructions else ""}

QUY TẮC ĐỊNH DẠNG BẮT BUỘC:
1. CHỈ trả về DUY NHẤT một khối JSON hợp lệ (UTF-8), bọc trong ```json ... ``` và KHÔNG thêm lời giải thích ngoài JSON.
2. Công thức Toán học dùng LaTeX chuẩn: inline `$...$`, block `$$...$$`. Lưu ý escape dấu gạch chéo ngược thành `\\\\` trong chuỗi JSON (ví dụ: `"$\\\\frac{{1}}{{2}}$"`, `"$x^2 + 1$"`).
3. Mức độ nhận thức `cognitive_level` CHỈ nhận một trong 3 giá trị: `"NB"` (Nhận biết), `"TH"` (Thông hiểu), `"VD"` (Vận dụng).
4. Cấu trúc từng dạng câu hỏi (`question_type`):
   - `"mcq"` (Dạng 1 - 4 lựa chọn): `choices` gồm đúng 4 phần tử key `"A"`, `"B"`, `"C"`, `"D"`; `correct` là 1 chữ cái `"A"|"B"|"C"|"D"`.
   - `"true_false"` (Dạng 2 - Đúng/Sai 4 ý): `statements` gồm đúng 4 phần tử key `"a"`, `"b"`, `"c"`, `"d"`, mỗi phần tử có `"text"` và `"is_true"` (`true`/`false` dạng boolean).
   - `"short_answer"` (Dạng 3 - Trả lời ngắn): `accepted_answers` là mảng chuỗi các đáp án chấp nhận (vd `["12.5", "12,5"]`), tùy chọn `numeric_tolerance` (số, vd `0.01` hoặc `null`).
   - `"essay"` (Tự luận): `model_answer` (đáp án mẫu), `grading_guide` (hướng dẫn chấm), `allow_attachment` (`true`/`false`).

MẪU SCHEMA JSON BẮT BUỘC (`{SCHEMA_VERSION}`):
```json
{{
  "schema_version": "{SCHEMA_VERSION}",
  "questions": [
    {{
      "question_type": "mcq",
      "cognitive_level": "NB",
      "topic_code": "{topics[0].code if topics else ''}",
      "points": 0.25,
      "stem": "Kết quả của biểu thức `7 // 2` trong Python là bao nhiêu?",
      "choices": [
        {{"key": "A", "text": "3"}},
        {{"key": "B", "text": "3.5"}},
        {{"key": "C", "text": "4"}},
        {{"key": "D", "text": "1"}}
      ],
      "correct": "A",
      "explanation": "Phép toán `//` là chia lấy phần nguyên nên `7 // 2 = 3`.",
      "tags": ["Python", "CT2018"]
    }},
    {{
      "question_type": "true_false",
      "cognitive_level": "TH",
      "topic_code": "{topics[0].code if topics else ''}",
      "points": 1.0,
      "stem": "Cho đoạn chương trình Python tính tổng các số chẵn từ 1 đến $n$. Xét tính đúng/sai của các phát biểu sau:",
      "statements": [
        {{"key": "a", "text": "Vòng lặp `for i in range(1, n+1)` duyệt đủ các số từ $1$ đến $n$.", "is_true": true}},
        {{"key": "b", "text": "Điều kiện kiểm tra số chẵn là `i % 2 == 1`.", "is_true": false}},
        {{"key": "c", "text": "Với $n = 6$, kết quả tổng bằng $12$.", "is_true": true}},
        {{"key": "d", "text": "Độ phức tạp thời gian của thuật toán là $O(n^2)$.", "is_true": false}}
      ],
      "explanation": "Các số chẵn từ 1 đến 6 là 2, 4, 6 (tổng 12); độ phức tạp là $O(n)$.",
      "tags": ["Vòng lặp"]
    }},
    {{
      "question_type": "short_answer",
      "cognitive_level": "VD",
      "topic_code": "{topics[0].code if topics else ''}",
      "points": 0.5,
      "stem": "Giá trị thập phân của số nhị phân $10110_2$ là bao nhiêu?",
      "accepted_answers": ["22"],
      "numeric_tolerance": null,
      "explanation": "$16 + 4 + 2 = 22$.",
      "tags": ["Hệ nhị phân"]
    }},
    {{
      "question_type": "essay",
      "cognitive_level": "VD",
      "topic_code": "{topics[0].code if topics else ''}",
      "points": 2.0,
      "stem": "Viết hàm kiểm tra số nguyên tố trong Python và phân tích độ phức tạp.",
      "model_answer": "Duyệt ước từ 2 đến $\\\\lfloor\\\\sqrt{{n}}\\\\rfloor$.",
      "grading_guide": "Đúng thuật toán: 1.5đ; Phân tích đúng $O(\\\\sqrt{{n}})$: 0.5đ.",
      "allow_attachment": true,
      "tags": ["Số nguyên tố"]
    }}
  ]
}}
```"""
    return prompt


def _extract_json_text(raw_text):
    text = (raw_text or '').strip()
    if not text:
        return ''
    # Normalize curly/smart quotes if copied from rich editors
    text = text.replace('\u201c', '"').replace('\u201d', '"').replace('\u2018', "'").replace('\u2019', "'")
    fence = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    # Strip trailing commas before ] or }
    text = re.sub(r',\s*([}\]])', r'\1', text)
    return text


def _validate_single_question(raw_q, index, *, topic_by_code, default_topic, default_grade):
    errors = []
    if not isinstance(raw_q, dict):
        return None, [f'Câu #{index}: Không phải là đối tượng JSON hợp lệ.']

    qtype = str(raw_q.get('question_type', '')).strip().lower()
    if qtype not in ('mcq', 'true_false', 'short_answer', 'essay'):
        errors.append(f'Câu #{index}: question_type "{qtype}" không hợp lệ (chỉ nhận mcq, true_false, short_answer, essay).')

    stem = str(raw_q.get('stem', '')).strip()
    if not stem:
        errors.append(f'Câu #{index}: Thiếu nội dung câu hỏi (stem).')

    level = str(raw_q.get('cognitive_level', 'NB')).strip().upper()
    if level not in ('NB', 'TH', 'VD'):
        level = 'NB'

    try:
        points = Decimal(str(raw_q.get('points', '1.00'))).quantize(Decimal('0.01'))
        if points <= 0:
            points = Decimal('1.00')
    except (InvalidOperation, ValueError):
        points = Decimal('1.00')

    payload = {}
    if qtype == 'mcq':
        choices = raw_q.get('choices') or []
        if not isinstance(choices, list) or len(choices) < 2:
            errors.append(f'Câu #{index} (Dạng 1): Cần ít nhất 2 lựa chọn (khuyến nghị 4 lựa chọn A-D).')
        else:
            norm_choices = []
            keys_seen = set()
            for idx_c, ch in enumerate(choices):
                if isinstance(ch, dict):
                    k = str(ch.get('key', chr(65 + idx_c))).strip().upper()
                    t = str(ch.get('text', '')).strip()
                else:
                    k = chr(65 + idx_c)
                    t = str(ch).strip()
                norm_choices.append({'key': k, 'text': t})
                keys_seen.add(k)
            correct = str(raw_q.get('correct', '')).strip().upper()
            if correct not in keys_seen:
                errors.append(f'Câu #{index} (Dạng 1): Đáp án đúng "{correct}" không khớp với các phương án {sorted(keys_seen)}.')
            payload = {'choices': norm_choices, 'correct': correct}

    elif qtype == 'true_false':
        statements = raw_q.get('statements') or []
        if not isinstance(statements, list) or len(statements) != 4:
            errors.append(f'Câu #{index} (Dạng 2): Phải có đúng 4 ý a, b, c, d.')
        else:
            norm_stmts = []
            for idx_s, st in enumerate(statements):
                if not isinstance(st, dict) or 'text' not in st or 'is_true' not in st:
                    errors.append(f'Câu #{index} (Dạng 2): Ý #{idx_s + 1} thiếu trường "text" hoặc "is_true".')
                    continue
                norm_stmts.append({
                    'key': str(st.get('key', chr(97 + idx_s))).strip().lower(),
                    'text': str(st.get('text', '')).strip(),
                    'is_true': bool(st['is_true']),
                })
            payload = {'statements': norm_stmts}

    elif qtype == 'short_answer':
        acc = raw_q.get('accepted_answers')
        if isinstance(acc, str):
            acc = [a.strip() for a in acc.split('|') if a.strip()]
        if not isinstance(acc, list) or not [str(a).strip() for a in acc if str(a).strip()]:
            errors.append(f'Câu #{index} (Dạng 3): Cần ít nhất 1 đáp án trong "accepted_answers".')
        else:
            tol = raw_q.get('numeric_tolerance')
            if tol in ('', None):
                tol = None
            else:
                try:
                    tol = float(tol)
                except (TypeError, ValueError):
                    tol = None
            payload = {
                'accepted_answers': [str(a).strip() for a in acc if str(a).strip()],
                'numeric_tolerance': tol,
                'case_sensitive': bool(raw_q.get('case_sensitive', False)),
            }

    elif qtype == 'essay':
        payload = {
            'model_answer': str(raw_q.get('model_answer', '')).strip(),
            'grading_guide': str(raw_q.get('grading_guide', '')).strip(),
            'allow_attachment': bool(raw_q.get('allow_attachment', True)),
        }

    if errors:
        return None, errors

    tcode = str(raw_q.get('topic_code', '')).strip().upper()
    matched_topic = topic_by_code.get(tcode) or default_topic
    tags = [str(t).strip()[:64] for t in (raw_q.get('tags') or []) if str(t).strip()]
    qhash = compute_question_hash(qtype, stem)

    return {
        'index': index,
        'question_type': qtype,
        'cognitive_level': level,
        'topic_id': matched_topic.id if matched_topic else None,
        'topic_code': matched_topic.code if matched_topic else '',
        'topic_name': matched_topic.name if matched_topic else '',
        'grade_level': int(raw_q.get('grade_level') or default_grade or 0),
        'points': str(points),
        'stem': stem,
        'payload': payload,
        'explanation': str(raw_q.get('explanation', '')).strip(),
        'tags': tags,
        'content_hash': qhash,
    }, []


def parse_and_validate_ai_json(raw_text, *, default_subject=None, default_topic=None, default_grade=0):
    """Parse AI JSON output, validate all 4 CT 2018 types, and flag duplicates against existing DB."""
    cleaned = _extract_json_text(raw_text)
    if not cleaned:
        return {'valid': [], 'errors': ['Chưa có dữ liệu JSON đầu vào.'], 'total_parsed': 0}

    try:
        parsed = json.loads(cleaned)
    except ValueError as exc:
        return {
            'valid': [],
            'errors': [f'JSON không hợp lệ ({exc}). Mẹo: đảm bảo dấu \\ trong công thức LaTeX được escape thành \\\\.'],
            'total_parsed': 0,
        }

    if isinstance(parsed, dict):
        raw_list = parsed.get('questions')
        if not isinstance(raw_list, list):
            return {'valid': [], 'errors': ['Đối tượng JSON phải có mảng "questions": [...].'], 'total_parsed': 0}
    elif isinstance(parsed, list):
        raw_list = parsed
    else:
        return {'valid': [], 'errors': ['Dữ liệu JSON phải là một object chứa "questions" hoặc mảng các câu hỏi.'], 'total_parsed': 0}

    topics_qs = Topic.objects.filter(subject=default_subject) if default_subject else Topic.objects.all()
    topic_by_code = {t.code.upper(): t for t in topics_qs}

    valid = []
    errors = []
    for idx, item in enumerate(raw_list, start=1):
        norm, errs = _validate_single_question(
            item, idx, topic_by_code=topic_by_code, default_topic=default_topic, default_grade=default_grade,
        )
        if errs:
            errors.extend(errs)
        elif norm:
            valid.append(norm)

    # Duplicate check against existing Questions
    hashes = {v['content_hash'] for v in valid}
    existing_hashes = set(Question.objects.filter(content_hash__in=hashes, is_archived=False).values_list('content_hash', flat=True))
    seen_in_batch = set()
    for v in valid:
        v['is_duplicate'] = (v['content_hash'] in existing_hashes) or (v['content_hash'] in seen_in_batch)
        seen_in_batch.add(v['content_hash'])

    return {'valid': valid, 'errors': errors, 'total_parsed': len(raw_list)}


@transaction.atomic
def commit_imported_questions(
    validated_items,
    *,
    owner,
    subject=None,
    default_grade=0,
    share_scope='private',
    shared_departments=None,
    create_quiz_title='',
):
    """Bulk-create Questions from validated preview items and optionally create a ready-to-assign Quiz."""
    created_questions = []
    for item in validated_items:
        q = Question.objects.create(
            owner=owner,
            subject=subject,
            topic_id=item.get('topic_id'),
            grade_level=int(item.get('grade_level') or default_grade or 0),
            cognitive_level=item.get('cognitive_level', 'NB'),
            question_type=item['question_type'],
            stem=item['stem'],
            payload=item['payload'],
            explanation=item.get('explanation', ''),
            default_points=Decimal(str(item.get('points', '1.00'))),
            share_scope=share_scope,
        )
        if shared_departments:
            q.shared_departments.set(shared_departments)
        for tag_name in (item.get('tags') or [])[:8]:
            t_obj, _ = ResourceTag.objects.get_or_create(name=tag_name)
            q.tags.add(t_obj)
        created_questions.append((q, Decimal(str(item.get('points', '1.00')))))

    created_quiz = None
    created_resource = None
    if create_quiz_title and created_questions:
        created_quiz = Quiz.objects.create(
            title=create_quiz_title.strip(),
            owner=owner,
            subject=subject,
            grade_level=int(default_grade or 0),
        )
        for idx, (q, pts) in enumerate(created_questions):
            QuizQuestion.objects.create(quiz=created_quiz, question=q, order=idx, points=pts)

        ct = ContentType.objects.get_for_model(Quiz)
        created_resource = Resource.objects.create(
            title=created_quiz.title,
            owner=owner,
            subject=subject,
            grade_level=int(default_grade or 0),
            share_scope=share_scope,
            handler_code='quiz',
            content_type=ct,
            object_id=created_quiz.id,
            config={'quiz_id': created_quiz.id},
        )
        if shared_departments:
            created_resource.shared_departments.set(shared_departments)
        created_resource.create_new_version(
            payload={'quiz_id': created_quiz.id, 'question_count': len(created_questions)},
            changelog=f'Tạo tự động từ nhập {len(created_questions)} câu hỏi',
            created_by=owner,
        )

    return {
        'questions': [q for q, _ in created_questions],
        'quiz': created_quiz,
        'resource': created_resource,
    }


def generate_excel_template_bytes():
    """Generate a clean .xlsx template for teachers who prefer Excel question import."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Questions'
    headers = [
        'question_type', 'cognitive_level', 'topic_code', 'points', 'stem',
        'opt_A', 'opt_B', 'opt_C', 'opt_D', 'answer', 'explanation', 'tags',
    ]
    ws.append(headers)
    ws.append([
        'mcq', 'NB', '', 0.25, 'Kết quả của 2 + 3 là?',
        '4', '5', '6', '7', 'B', '2 + 3 = 5', 'Toan,CoBan',
    ])
    ws.append([
        'true_false', 'TH', '', 1.0, 'Xét các mệnh đề về Python:',
        'Python phân biệt chữ hoa thường', 'List là bất biến', 'Tuple là bất biến', 'Dict dùng cặp key-value',
        'T,F,T,T', 'List có thể thay đổi phần tử.', 'Python',
    ])
    ws.append([
        'short_answer', 'VD', '', 0.5, 'Giá trị của 2^10 là?',
        '', '', '', '', '1024', '2 mũ 10 = 1024', 'NhiPhan',
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_excel_questions(uploaded_file, *, default_subject=None, default_topic=None, default_grade=0):
    """Parse an uploaded .xlsx file into the same validated structure as AI JSON import."""
    import openpyxl

    wb = openpyxl.load_workbook(uploaded_file, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        return {'valid': [], 'errors': ['File Excel không có dòng dữ liệu nào.'], 'total_parsed': 0}

    headers = [str(h or '').strip().lower() for h in rows[0]]
    raw_questions = []
    for r in rows[1:]:
        if not any(r):
            continue
        row_map = {headers[i]: (r[i] if i < len(r) else '') for i in range(len(headers))}
        qtype = str(row_map.get('question_type', 'mcq')).strip().lower()
        ans_raw = str(row_map.get('answer', '')).strip()
        q_dict = {
            'question_type': qtype,
            'cognitive_level': str(row_map.get('cognitive_level', 'NB')).strip().upper(),
            'topic_code': str(row_map.get('topic_code', '')).strip(),
            'points': str(row_map.get('points', '1.00') or '1.00'),
            'stem': str(row_map.get('stem', '')).strip(),
            'explanation': str(row_map.get('explanation', '')).strip(),
            'tags': [t.strip() for t in str(row_map.get('tags', '')).split(',') if t.strip()],
        }
        if qtype == 'mcq':
            q_dict['choices'] = [
                {'key': 'A', 'text': str(row_map.get('opt_a', '')).strip()},
                {'key': 'B', 'text': str(row_map.get('opt_b', '')).strip()},
                {'key': 'C', 'text': str(row_map.get('opt_c', '')).strip()},
                {'key': 'D', 'text': str(row_map.get('opt_d', '')).strip()},
            ]
            q_dict['correct'] = ans_raw.upper()
        elif qtype == 'true_false':
            flags = [f.strip().upper() in ('T', 'TRUE', '1', 'D', 'Đ', 'ĐÚNG') for f in ans_raw.split(',')]
            while len(flags) < 4:
                flags.append(False)
            q_dict['statements'] = [
                {'key': 'a', 'text': str(row_map.get('opt_a', '')).strip(), 'is_true': flags[0]},
                {'key': 'b', 'text': str(row_map.get('opt_b', '')).strip(), 'is_true': flags[1]},
                {'key': 'c', 'text': str(row_map.get('opt_c', '')).strip(), 'is_true': flags[2]},
                {'key': 'd', 'text': str(row_map.get('opt_d', '')).strip(), 'is_true': flags[3]},
            ]
        elif qtype == 'short_answer':
            q_dict['accepted_answers'] = [a.strip() for a in ans_raw.split('|') if a.strip()]
        elif qtype == 'essay':
            q_dict['model_answer'] = ans_raw
        raw_questions.append(q_dict)

    return parse_and_validate_ai_json(
        json.dumps({'schema_version': SCHEMA_VERSION, 'questions': raw_questions}),
        default_subject=default_subject,
        default_topic=default_topic,
        default_grade=default_grade,
    )


def parse_docx_questions(uploaded_file, *, default_subject=None, default_topic=None, default_grade=0):
    """Parse structured Word (.docx) MCQ paragraphs (`Câu 1: ...`, `A. ...`, `Đáp án: B`) into validated items."""
    import docx

    document = docx.Document(uploaded_file)
    lines = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]

    raw_questions = []
    cur = None

    def flush():
        if cur and cur.get('stem'):
            raw_questions.append(cur)

    for line in lines:
        m_q = re.match(r'^(?:Câu|Cau|Question)\s*\d+\s*[:.)]\s*(.+)$', line, re.IGNORECASE)
        if m_q:
            flush()
            cur = {
                'question_type': 'mcq',
                'cognitive_level': 'NB',
                'points': '0.25',
                'stem': m_q.group(1).strip(),
                'choices': [],
                'correct': '',
                'explanation': '',
            }
            continue
        if not cur:
            continue
        m_opt = re.match(r'^([A-D])\s*[.)]\s*(.+)$', line)
        if m_opt:
            cur['choices'].append({'key': m_opt.group(1).upper(), 'text': m_opt.group(2).strip()})
            continue
        m_ans = re.match(r'^(?:Đáp án|Dap an|Answer)\s*[:\-]\s*([A-D])\b', line, re.IGNORECASE)
        if m_ans:
            cur['correct'] = m_ans.group(1).upper()
            continue
        m_exp = re.match(r'^(?:Lời giải|Giải thích|Explanation)\s*[:\-]\s*(.+)$', line, re.IGNORECASE)
        if m_exp:
            cur['explanation'] = m_exp.group(1).strip()
            continue
        # Continuation line of stem
        if not cur['choices']:
            cur['stem'] += '\n' + line

    flush()
    if not raw_questions:
        return {
            'valid': [],
            'errors': [
                'Không nhận diện được câu hỏi trong file Word. '
                'Định dạng chuẩn: "Câu 1: ...", các dòng "A. ...", "B. ...", "C. ...", "D. ...", "Đáp án: A". '
                'Gợi ý: dùng chức năng Nhập bằng Prompt AI để chuyển đổi mọi file Word bất kỳ!'
            ],
            'total_parsed': 0,
        }

    return parse_and_validate_ai_json(
        json.dumps({'schema_version': SCHEMA_VERSION, 'questions': raw_questions}),
        default_subject=default_subject,
        default_topic=default_topic,
        default_grade=default_grade,
    )
