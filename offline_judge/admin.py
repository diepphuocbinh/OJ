from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from offline_judge.models import (
    OfflineExam,
    OfflineExamProblem,
    OfflineJudgeHistory,
    OfflineStudent,
    OfflineSubmission,
)


class OfflineExamProblemInline(admin.TabularInline):
    model = OfflineExamProblem
    extra = 0
    raw_id_fields = ('problem',)
    fields = ('order', 'problem', 'custom_code', 'max_points', 'input_file', 'output_file')
    ordering = ('order', 'id')


@admin.register(OfflineExam)
class OfflineExamAdmin(admin.ModelAdmin):
    list_display = ('name', 'exam_date', 'status', 'auto_strip_freopen', 'created_by', 'created_at')
    list_filter = ('status', 'exam_date', 'auto_strip_freopen')
    search_fields = ('name', 'description')
    filter_horizontal = ('allowed_languages', 'selected_judges')
    readonly_fields = ('created_at', 'updated_at')
    inlines = (OfflineExamProblemInline,)
    date_hierarchy = 'exam_date'

    def save_model(self, request, obj, form, change):
        if not obj.pk and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(OfflineExamProblem)
class OfflineExamProblemAdmin(admin.ModelAdmin):
    list_display = ('exam', 'order', 'problem', 'custom_code', 'max_points', 'input_file', 'output_file')
    list_filter = ('exam',)
    search_fields = ('exam__name', 'problem__code', 'problem__name', 'custom_code')
    raw_id_fields = ('problem',)
    ordering = ('exam', 'order', 'id')


@admin.register(OfflineStudent)
class OfflineStudentAdmin(admin.ModelAdmin):
    list_display = ('exam', 'folder_name', 'student_code', 'exam_code', 'full_name', 'class_school')
    list_filter = ('exam',)
    search_fields = ('folder_name', 'student_code', 'exam_code', 'full_name', 'class_school')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(OfflineSubmission)
class OfflineSubmissionAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'exam',
        'student',
        'exam_problem',
        'original_filename',
        'language',
        'match_status',
        'is_active',
        'score',
        'dmoj_submission',
        'updated_at',
    )
    list_filter = ('exam', 'match_status', 'is_active', 'language')
    search_fields = (
        'original_filename',
        'student__folder_name',
        'student__student_code',
        'student__exam_code',
        'student__full_name',
        'exam_problem__custom_code',
        'exam_problem__problem__code',
    )
    raw_id_fields = ('student', 'exam_problem', 'dmoj_submission')
    readonly_fields = ('created_at', 'updated_at')


@admin.register(OfflineJudgeHistory)
class OfflineJudgeHistoryAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'offline_submission',
        'action',
        'status_result',
        'old_score',
        'new_score',
        'dmoj_submission',
        'triggered_by',
        'created_at',
    )
    list_filter = ('action', 'status_result', 'offline_submission__exam')
    search_fields = (
        'offline_submission__student__folder_name',
        'offline_submission__original_filename',
        'note',
    )
    raw_id_fields = ('offline_submission', 'dmoj_submission', 'triggered_by')
    readonly_fields = ('created_at',)
