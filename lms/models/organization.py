from django.db import models
from django.utils.text import slugify


GRADE_LEVEL_CHOICES = [
    (0, 'Chung / Đội tuyển'),
    (6, 'Khối 6'),
    (7, 'Khối 7'),
    (8, 'Khối 8'),
    (9, 'Khối 9'),
    (10, 'Khối 10'),
    (11, 'Khối 11'),
    (12, 'Khối 12'),
]

SHARE_SCOPE_CHOICES = [
    ('private', 'Cá nhân'),
    ('department', 'Tổ chuyên môn'),
    ('school', 'Toàn trường (Giáo viên)'),
    ('public_teachers', 'Cộng đồng giáo viên CSOJ'),
]


class Subject(models.Model):
    """Standardized subject catalog (Tin học, Toán học, Lập trình thi đấu...)."""

    code = models.CharField(max_length=32, unique=True, verbose_name='Mã môn')
    name = models.CharField(max_length=128, verbose_name='Tên môn học')
    icon = models.CharField(max_length=64, default='fa-book', verbose_name='Biểu tượng')
    color = models.CharField(max_length=16, default='#2563eb', verbose_name='Màu nhận diện')
    description = models.TextField(blank=True, verbose_name='Mô tả')
    order = models.PositiveIntegerField(default=0, verbose_name='Thứ tự')
    is_active = models.BooleanField(default=True, verbose_name='Đang sử dụng')

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'Môn học'
        verbose_name_plural = 'Môn học'

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.name} ({self.code})'


class Topic(models.Model):
    """Curriculum topic / sub-topic under a Subject and Grade level (CT 2018 ready)."""

    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name='topics',
        verbose_name='Môn học',
    )
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='children',
        verbose_name='Chủ đề cha',
    )
    code = models.CharField(max_length=64, verbose_name='Mã chủ đề')
    name = models.CharField(max_length=255, verbose_name='Tên chủ đề')
    grade_level = models.PositiveSmallIntegerField(
        choices=GRADE_LEVEL_CHOICES,
        default=0,
        db_index=True,
        verbose_name='Khối lớp',
    )
    order = models.PositiveIntegerField(default=0, verbose_name='Thứ tự')
    description = models.TextField(blank=True, verbose_name='Mô tả')

    class Meta:
        ordering = ['subject', 'grade_level', 'order', 'name']
        unique_together = [('subject', 'code')]
        verbose_name = 'Chủ đề'
        verbose_name_plural = 'Chủ đề'

    def save(self, *args, **kwargs):
        if not self.code:
            base = slugify(self.name)[:40] or 'topic'
            self.code = f'{self.subject.code}_{self.grade_level}_{base}'.upper()
        super().save(*args, **kwargs)

    def __str__(self):
        grade = f'K{self.grade_level}' if self.grade_level else 'Chung'
        if self.parent_id:
            return f'[{grade}] {self.parent.name} › {self.name}'
        return f'[{grade}] {self.name}'


class Department(models.Model):
    """Subject department (Tổ chuyên môn) isolated from student-facing judge.Organization."""

    name = models.CharField(max_length=200, verbose_name='Tên tổ chuyên môn')
    slug = models.SlugField(max_length=120, unique=True, verbose_name='Đường dẫn')
    organization = models.ForeignKey(
        'judge.Organization',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lms_departments',
        verbose_name='Trường / Tổ chức CSOJ',
    )
    subjects = models.ManyToManyField(
        Subject,
        blank=True,
        related_name='departments',
        verbose_name='Các môn phụ trách',
    )
    description = models.TextField(blank=True, verbose_name='Mô tả')
    is_active = models.BooleanField(default=True, verbose_name='Đang hoạt động')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Tổ chuyên môn'
        verbose_name_plural = 'Tổ chuyên môn'
        permissions = [
            ('create_course', 'Có thể tạo khóa học và lớp học LMS'),
            ('manage_library', 'Có thể tạo và quản lý kho học liệu LMS'),
            ('manage_department', 'Có thể quản lý tổ chuyên môn LMS'),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or 'to-chuyen-mon'
            candidate = base[:100]
            idx = 1
            while Department.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
                idx += 1
                candidate = f'{base[:90]}-{idx}'
            self.slug = candidate
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class DepartmentMembership(models.Model):
    """Teacher membership inside a Subject Department."""

    ROLE_CHOICES = [
        ('head', 'Tổ trưởng'),
        ('member', 'Giáo viên'),
    ]

    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        related_name='memberships',
        verbose_name='Tổ chuyên môn',
    )
    profile = models.ForeignKey(
        'judge.Profile',
        on_delete=models.CASCADE,
        related_name='lms_department_memberships',
        verbose_name='Giáo viên',
    )
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default='member', verbose_name='Vai trò')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('department', 'profile')]
        ordering = ['role', 'profile__user__username']
        verbose_name = 'Thành viên tổ chuyên môn'
        verbose_name_plural = 'Thành viên tổ chuyên môn'

    def __str__(self):
        return f'{self.profile} @ {self.department} ({self.get_role_display()})'
