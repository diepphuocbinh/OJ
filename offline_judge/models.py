import os

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


def default_ext_mapping():
    return {
        '.cpp': 'CPP14',
        '.cc': 'CPP14',
        '.cxx': 'CPP14',
        '.c': 'C11',
        '.py': 'PY3',
        '.pas': 'PAS',
        '.pp': 'PAS',
        '.java': 'JAVA',
    }


class OfflineExam(models.Model):
    STATUS_DRAFT = 'DRAFT'
    STATUS_GRADING = 'GRADING'
    STATUS_LOCKED = 'LOCKED'
    STATUS_CHOICES = (
        (STATUS_DRAFT, _('Nháp (Draft)')),
        (STATUS_GRADING, _('Đang chấm (Grading)')),
        (STATUS_LOCKED, _('Đã khóa (Locked)')),
    )

    name = models.CharField(
        max_length=255,
        verbose_name=_('Tên kỳ thi'),
    )
    exam_date = models.DateField(
        default=timezone.localdate,
        null=True,
        blank=True,
        verbose_name=_('Ngày thi'),
    )
    description = models.TextField(
        blank=True,
        default='',
        verbose_name=_('Ghi chú'),
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        db_index=True,
        verbose_name=_('Trạng thái'),
    )
    allowed_languages = models.ManyToManyField(
        'judge.Language',
        blank=True,
        related_name='offline_exams',
        verbose_name=_('Ngôn ngữ cho phép'),
    )
    ext_mapping = models.JSONField(
        default=default_ext_mapping,
        blank=True,
        verbose_name=_('Ánh xạ đuôi file'),
        help_text=_('JSON ánh xạ đuôi file sang mã ngôn ngữ CSOJ, ví dụ {".cpp": "CPP14", ".py": "PY3"}.'),
    )
    selected_judges = models.ManyToManyField(
        'judge.Judge',
        blank=True,
        related_name='offline_exams',
        verbose_name=_('Máy chấm chỉ định'),
        help_text=_('Để trống để sử dụng tất cả máy chấm đang hoạt động.'),
    )
    auto_strip_freopen = models.BooleanField(
        default=True,
        verbose_name=_('Tự động vô hiệu hóa freopen'),
        help_text=_('Tự động vô hiệu hóa lệnh freopen/assign khi bài trên CSOJ dùng Standard I/O.'),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_offline_exams',
        verbose_name=_('Người tạo'),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_('Ngày tạo'))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_('Cập nhật lần cuối'))

    class Meta:
        ordering = ['-exam_date', '-created_at']
        verbose_name = _('Kỳ thi offline')
        verbose_name_plural = _('Các kỳ thi offline')
        permissions = (
            ('manage_exam', _('Can manage offline exams and grading')),
        )

    def __str__(self):
        return self.name

    @property
    def is_locked(self):
        return self.status == self.STATUS_LOCKED

    def get_normalized_ext_mapping(self):
        """Return lowercase extension -> uppercase language key mapping."""
        raw = self.ext_mapping if isinstance(self.ext_mapping, dict) else {}
        normalized = {}
        for ext, lang_key in raw.items():
            if not ext or not lang_key:
                continue
            clean_ext = str(ext).strip().lower()
            if not clean_ext.startswith('.'):
                clean_ext = '.' + clean_ext
            normalized[clean_ext] = str(lang_key).strip()
        return normalized

    def get_temp_storage_dir(self):
        media_root = getattr(settings, 'MEDIA_ROOT', '') or os.path.join(settings.BASE_DIR, 'media')
        return os.path.join(media_root, 'offline_judge', f'exam_{self.pk}')

    def get_absolute_url(self):
        return reverse('offline_judge:exam_detail', args=[self.pk])


class OfflineExamProblem(models.Model):
    exam = models.ForeignKey(
        OfflineExam,
        on_delete=models.CASCADE,
        related_name='exam_problems',
        verbose_name=_('Kỳ thi'),
    )
    problem = models.ForeignKey(
        'judge.Problem',
        on_delete=models.CASCADE,
        related_name='offline_exam_problems',
        verbose_name=_('Bài tập CSOJ'),
    )
    order = models.PositiveIntegerField(
        default=1,
        verbose_name=_('Thứ tự'),
    )
    custom_code = models.CharField(
        max_length=64,
        blank=True,
        default='',
        verbose_name=_('Mã bài tùy biến'),
        help_text=_('Mã bài để đối chiếu tên file thí sinh nếu khác problem.code (ví dụ: BAI1).'),
    )
    max_points = models.FloatField(
        default=100.0,
        validators=[MinValueValidator(0.0)],
        verbose_name=_('Điểm tối đa'),
    )
    input_file = models.CharField(
        max_length=128,
        blank=True,
        default='',
        verbose_name=_('File Input tùy biến'),
        help_text=_('Ví dụ: BAI1.INP (để trống nếu dùng theo cấu hình gốc của bài).'),
    )
    output_file = models.CharField(
        max_length=128,
        blank=True,
        default='',
        verbose_name=_('File Output tùy biến'),
        help_text=_('Ví dụ: BAI1.OUT (để trống nếu dùng theo cấu hình gốc của bài).'),
    )

    class Meta:
        ordering = ['order', 'id']
        unique_together = (('exam', 'problem'),)
        verbose_name = _('Bài thi offline')
        verbose_name_plural = _('Các bài thi offline')

    def __str__(self):
        return f'{self.exam.name} - {self.effective_code} ({self.problem.code})'

    @property
    def effective_code(self):
        return (self.custom_code or self.problem.code).strip()

    @property
    def effective_code_upper(self):
        return self.effective_code.upper()


class OfflineStudent(models.Model):
    exam = models.ForeignKey(
        OfflineExam,
        on_delete=models.CASCADE,
        related_name='students',
        verbose_name=_('Kỳ thi'),
    )
    folder_name = models.CharField(
        max_length=255,
        verbose_name=_('Tên thư mục gốc'),
        help_text=_('SBD, Mã phách hoặc Họ tên từ thư mục bài làm trong file ZIP.'),
    )
    student_code = models.CharField(
        max_length=64,
        blank=True,
        default='',
        db_index=True,
        verbose_name=_('Số báo danh (SBD)'),
    )
    exam_code = models.CharField(
        max_length=64,
        blank=True,
        default='',
        db_index=True,
        verbose_name=_('Mã phách'),
    )
    full_name = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name=_('Họ và tên'),
    )
    class_school = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name=_('Lớp / Trường'),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_('Ngày tạo'))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_('Cập nhật lần cuối'))

    class Meta:
        ordering = ['student_code', 'folder_name', 'id']
        unique_together = (('exam', 'folder_name'),)
        verbose_name = _('Thí sinh offline')
        verbose_name_plural = _('Danh sách thí sinh offline')

    def __str__(self):
        parts = [self.folder_name]
        if self.full_name:
            parts.append(self.full_name)
        return ' - '.join(parts)

    @property
    def display_code(self):
        return self.student_code or self.exam_code or self.folder_name


class OfflineSubmission(models.Model):
    MATCH_MATCHED = 'MATCHED'
    MATCH_UNMATCHED = 'UNMATCHED_NAME'
    MATCH_DUPLICATE = 'DUPLICATE'
    MATCH_EMPTY_OR_ERROR = 'EMPTY_OR_ERROR'
    MATCH_STATUS_CHOICES = (
        (MATCH_MATCHED, _('Khớp hợp lệ')),
        (MATCH_UNMATCHED, _('Sai tên bài / Không khớp')),
        (MATCH_DUPLICATE, _('Nộp trùng bài')),
        (MATCH_EMPTY_OR_ERROR, _('File rỗng / Lỗi')),
    )

    exam = models.ForeignKey(
        OfflineExam,
        on_delete=models.CASCADE,
        related_name='submissions',
        verbose_name=_('Kỳ thi'),
    )
    student = models.ForeignKey(
        OfflineStudent,
        on_delete=models.CASCADE,
        related_name='submissions',
        verbose_name=_('Thí sinh'),
    )
    exam_problem = models.ForeignKey(
        OfflineExamProblem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='submissions',
        verbose_name=_('Bài thi'),
    )
    original_filename = models.CharField(
        max_length=255,
        verbose_name=_('Tên file gốc'),
    )
    file_path = models.CharField(
        max_length=512,
        blank=True,
        default='',
        verbose_name=_('Đường dẫn file tạm'),
    )
    source_code = models.TextField(
        blank=True,
        default='',
        verbose_name=_('Mã nguồn gốc'),
    )
    language = models.ForeignKey(
        'judge.Language',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='offline_submissions',
        verbose_name=_('Ngôn ngữ'),
    )
    match_status = models.CharField(
        max_length=20,
        choices=MATCH_STATUS_CHOICES,
        default=MATCH_UNMATCHED,
        db_index=True,
        verbose_name=_('Trạng thái khớp'),
    )
    error_note = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name=_('Ghi chú lỗi / cảnh báo'),
    )
    dmoj_submission = models.OneToOneField(
        'judge.Submission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='offline_submission',
        verbose_name=_('Bài nộp CSOJ'),
    )
    score = models.FloatField(
        default=0.0,
        verbose_name=_('Điểm quy đổi'),
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name=_('File chính được chấm'),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_('Ngày tạo'))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_('Cập nhật lần cuối'))

    class Meta:
        ordering = ['student__folder_name', 'exam_problem__order', 'original_filename']
        verbose_name = _('Bài nộp offline')
        verbose_name_plural = _('Các bài nộp offline')
        indexes = [
            models.Index(fields=['exam', 'match_status']),
            models.Index(fields=['exam', 'student', 'exam_problem', 'is_active']),
            models.Index(fields=['exam', 'is_active']),
        ]

    def __str__(self):
        return f'{self.student.folder_name}/{self.original_filename}'

    def compute_score_from_dmoj(self, dmoj_sub=None):
        """Scale judge.Submission test case points to OfflineExamProblem.max_points."""
        sub = dmoj_sub or self.dmoj_submission
        if sub is None or self.exam_problem is None:
            return 0.0
        # Guard against stale links if problem or language ever diverges
        if sub.problem_id != self.exam_problem.problem_id:
            return 0.0
        if self.language_id and sub.language_id != self.language_id:
            return 0.0
        if not sub.is_graded or sub.status in ('CE', 'IE', 'AB'):
            return 0.0
        case_total = sub.case_total or 0.0
        case_points = sub.case_points or 0.0
        if case_total <= 0:
            return 0.0
        scaled = round((case_points / case_total) * self.exam_problem.max_points, 3)
        if not self.exam_problem.problem.partial and case_points < case_total:
            return 0.0
        return scaled

    def sync_score_from_dmoj(self, save=True):
        """Synchronize score from linked dmoj_submission if finished grading."""
        if self.dmoj_submission is None or not self.dmoj_submission.is_graded:
            return self.score
        new_score = self.compute_score_from_dmoj()
        if save and new_score != self.score:
            self.score = new_score
            self.save(update_fields=['score', 'updated_at'])
        else:
            self.score = new_score
        return self.score

    @property
    def can_be_judged(self):
        return (
            self.is_active
            and self.match_status == self.MATCH_MATCHED
            and self.exam_problem_id is not None
            and self.language_id is not None
            and bool(self.source_code.strip())
        )


class OfflineJudgeHistory(models.Model):
    ACTION_INITIAL_JUDGE = 'INITIAL_JUDGE'
    ACTION_REJUDGE_SINGLE = 'REJUDGE_SINGLE'
    ACTION_REJUDGE_PROBLEM = 'REJUDGE_PROBLEM'
    ACTION_RECALCULATE = 'RECALCULATE'
    ACTION_CHOICES = (
        (ACTION_INITIAL_JUDGE, _('Chấm lần đầu')),
        (ACTION_REJUDGE_SINGLE, _('Chấm lại 1 bài nộp')),
        (ACTION_REJUDGE_PROBLEM, _('Chấm lại theo bài thi')),
        (ACTION_RECALCULATE, _('Tính lại điểm')),
    )

    offline_submission = models.ForeignKey(
        OfflineSubmission,
        on_delete=models.CASCADE,
        related_name='judge_histories',
        verbose_name=_('Bài nộp offline'),
    )
    dmoj_submission = models.ForeignKey(
        'judge.Submission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='offline_judge_histories',
        verbose_name=_('Bài nộp CSOJ'),
    )
    action = models.CharField(
        max_length=24,
        choices=ACTION_CHOICES,
        verbose_name=_('Thao tác'),
    )
    old_score = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_('Điểm cũ'),
    )
    new_score = models.FloatField(
        null=True,
        blank=True,
        verbose_name=_('Điểm mới'),
    )
    status_result = models.CharField(
        max_length=16,
        blank=True,
        default='',
        verbose_name=_('Kết quả trạng thái'),
    )
    note = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name=_('Ghi chú'),
    )
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='offline_judge_actions',
        verbose_name=_('Người thực hiện'),
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        verbose_name=_('Thời gian'),
    )

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = _('Lịch sử chấm bài offline')
        verbose_name_plural = _('Lịch sử chấm bài offline')

    def __str__(self):
        return f'{self.offline_submission} [{self.action}] ({self.status_result or "-"})'
