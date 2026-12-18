from decimal import Decimal
import secrets

from django.db import models
from django.utils import timezone

from lms.models.course import Classroom, CourseItem
from lms.models.library import ResourceVersion


def generate_attempt_token():
    return secrets.token_hex(24)


class Attempt(models.Model):
    """Version-pinned attempt record for any interactive/assessed CourseItem."""

    STATUS_CHOICES = [
        ('in_progress', 'Đang làm bài'),
        ('submitted', 'Đã nộp'),
        ('graded', 'Đã chấm điểm'),
        ('expired', 'Hết giờ'),
        ('locked', 'Bị khóa (vi phạm)'),
    ]

    course_item = models.ForeignKey(
        CourseItem,
        on_delete=models.CASCADE,
        related_name='attempts',
    )
    profile = models.ForeignKey(
        'judge.Profile',
        on_delete=models.CASCADE,
        related_name='lms_attempts',
    )
    resource_version = models.ForeignKey(
        ResourceVersion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='attempts',
    )
    attempt_number = models.PositiveIntegerField(default=1)
    attempt_token = models.CharField(max_length=64, unique=True, default=generate_attempt_token)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='in_progress', db_index=True)

    started_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    max_score = models.DecimalField(max_digits=7, decimal_places=2, default=Decimal('10.00'))
    progress_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))

    attempt_snapshot = models.JSONField(default=dict, blank=True)
    answers = models.JSONField(default=dict, blank=True)
    result_detail = models.JSONField(default=dict, blank=True)

    elapsed_seconds = models.PositiveIntegerField(default=0)
    is_late = models.BooleanField(default=False)
    cheat_flag = models.BooleanField(default=False)
    external_submission_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-started_at', '-id']
        indexes = [
            models.Index(fields=['course_item', 'profile', 'status']),
        ]
        verbose_name = 'Lần làm bài'
        verbose_name_plural = 'Lần làm bài'

    def is_expired_server_side(self, grace_seconds=0):
        if not self.expires_at:
            return False
        return timezone.now() > (self.expires_at + timezone.timedelta(seconds=grace_seconds))

    def __str__(self):
        return f'{self.profile} :: {self.course_item.display_title} (#{self.attempt_number})'


class AntiCheatLog(models.Model):
    """Server-recorded anti-cheat telemetry events per attempt."""

    EVENT_TYPE_CHOICES = [
        ('tab_switch', 'Chuyển tab trình duyệt'),
        ('window_blur', 'Rời khỏi cửa sổ thi'),
        ('exit_fullscreen', 'Thoát chế độ toàn màn hình'),
        ('copy_paste', 'Sao chép / Dán bất thường'),
        ('suspicious_speed', 'Nộp bài nhanh bất thường'),
        ('auto_locked', 'Tự động khóa bài do vượt ngưỡng'),
    ]

    attempt = models.ForeignKey(
        Attempt,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='anti_cheat_logs',
    )
    profile = models.ForeignKey(
        'judge.Profile',
        on_delete=models.CASCADE,
        related_name='lms_anti_cheat_logs',
    )
    course_item = models.ForeignKey(
        CourseItem,
        on_delete=models.CASCADE,
        related_name='anti_cheat_logs',
    )
    event_type = models.CharField(max_length=32, choices=EVENT_TYPE_CHOICES, db_index=True)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Nhật ký chống gian lận'
        verbose_name_plural = 'Nhật ký chống gian lận'

    def __str__(self):
        return f'{self.profile} - {self.event_type} ({self.created_at:%Y-%m-%d %H:%M})'


class ReadingLog(models.Model):
    """Active reading telemetry for PDF/DOCX/PPTX resources."""

    course_item = models.ForeignKey(
        CourseItem,
        on_delete=models.CASCADE,
        related_name='reading_logs',
    )
    profile = models.ForeignKey(
        'judge.Profile',
        on_delete=models.CASCADE,
        related_name='lms_reading_logs',
    )
    resource_version = models.ForeignKey(
        ResourceVersion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    active_seconds = models.PositiveIntegerField(default=0)
    max_page_reached = models.PositiveIntegerField(default=0)
    total_pages = models.PositiveIntegerField(default=0)
    pages_visited = models.JSONField(default=dict, blank=True)
    completion_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    last_ping_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('course_item', 'profile')]
        verbose_name = 'Nhật ký đọc tài liệu'
        verbose_name_plural = 'Nhật ký đọc tài liệu'

    def __str__(self):
        return f'{self.profile} :: {self.course_item.display_title} ({self.completion_pct}%)'


class GradeEntry(models.Model):
    """Unified gradebook row per (course_item, profile) aggregating all resource handlers."""

    STATUS_CHOICES = [
        ('not_started', 'Chưa làm'),
        ('in_progress', 'Đang làm'),
        ('submitted', 'Đã nộp (chờ chấm)'),
        ('graded', 'Đã có điểm'),
        ('missing', 'Chưa nộp (quá hạn)'),
        ('disqualified', 'Bị loại / Vi phạm'),
    ]

    classroom = models.ForeignKey(
        Classroom,
        on_delete=models.CASCADE,
        related_name='grade_entries',
    )
    course_item = models.ForeignKey(
        CourseItem,
        on_delete=models.CASCADE,
        related_name='grade_entries',
    )
    profile = models.ForeignKey(
        'judge.Profile',
        on_delete=models.CASCADE,
        related_name='lms_grade_entries',
    )
    source_type = models.CharField(max_length=64, blank=True)

    raw_score = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    max_score = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal('10.00'))
    normalized_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)

    override_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    override_reason = models.CharField(max_length=255, blank=True)
    is_excused = models.BooleanField(default=False)
    final_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='not_started', db_index=True)
    is_late = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('course_item', 'profile')]
        indexes = [
            models.Index(fields=['classroom', 'profile']),
            models.Index(fields=['course_item', 'status']),
        ]
        verbose_name = 'Điểm thành phần'
        verbose_name_plural = 'Sổ điểm LMS'

    def recompute_final_score(self):
        if self.is_excused:
            self.final_score = None
        elif self.override_score is not None:
            self.final_score = self.override_score
        else:
            self.final_score = self.normalized_score
        return self.final_score

    def save(self, *args, **kwargs):
        self.recompute_final_score()
        update_fields = kwargs.get('update_fields')
        if update_fields is not None:
            fields = set(update_fields)
            if fields & {'normalized_score', 'override_score', 'is_excused'}:
                fields.add('final_score')
                kwargs['update_fields'] = list(fields)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.profile} :: {self.course_item.display_title} = {self.final_score}'
