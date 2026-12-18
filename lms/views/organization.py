"""Management hub for Subject Departments (Tổ chuyên môn), Subjects, and Topics."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from judge.models import Profile
from lms.forms import DepartmentForm, SubjectForm, TopicForm
from lms.models import Department, DepartmentMembership, Subject, Topic
from lms.permissions import is_department_head, is_lms_admin, is_lms_teacher


@login_required
def organization_hub(request):
    if not is_lms_teacher(request.user):
        raise PermissionDenied('Chỉ giáo viên mới được xem trang Tổ chuyên môn & Môn học.')

    admin_view = is_lms_admin(request.user)
    departments = Department.objects.select_related('organization').prefetch_related(
        'subjects', 'memberships__profile__user',
    )
    subjects = Subject.objects.prefetch_related('topics').order_by('order', 'name')
    topics = Topic.objects.select_related('subject', 'parent').order_by('subject__order', 'grade_level', 'order')

    return render(request, 'lms/organization_hub.html', {
        'title': 'Tổ chuyên môn, Môn học & Chủ đề',
        'nav_tab': ['lms'],
        'admin_view': admin_view,
        'departments': departments,
        'subjects': subjects,
        'topics': topics,
        'dept_form': DepartmentForm(),
        'subject_form': SubjectForm(),
        'topic_form': TopicForm(),
    })


@login_required
@require_POST
def department_create(request):
    if not is_lms_admin(request.user):
        raise PermissionDenied('Chỉ quản trị LMS mới được tạo Tổ chuyên môn.')
    form = DepartmentForm(request.POST)
    if form.is_valid():
        dept = form.save()
        messages.success(request, f'Đã tạo Tổ chuyên môn "{dept.name}".')
    else:
        messages.error(request, f'Lỗi tạo tổ: {form.errors.as_text()}')
    return redirect('lms:organization_hub')


@login_required
@require_POST
def department_add_member(request, dept_id):
    dept = get_object_or_404(Department, pk=dept_id)
    if not is_department_head(request.user, dept):
        raise PermissionDenied('Chỉ Tổ trưởng hoặc Quản trị LMS mới được thêm giáo viên vào tổ.')
    username = (request.POST.get('username') or '').strip()
    role = request.POST.get('role', 'member')
    if role not in ('head', 'member'):
        role = 'member'
    profile = Profile.objects.select_related('user').filter(user__username__iexact=username).first()
    if not profile:
        messages.error(request, f'Không tìm thấy tài khoản "{username}".')
    else:
        DepartmentMembership.objects.update_or_create(
            department=dept,
            profile=profile,
            defaults={'role': role},
        )
        messages.success(request, f'Đã thêm {profile.user.username} vào {dept.name}.')
    return redirect('lms:organization_hub')


@login_required
@require_POST
def subject_create(request):
    if not is_lms_admin(request.user):
        raise PermissionDenied('Chỉ quản trị LMS mới được thêm Môn học.')
    form = SubjectForm(request.POST)
    if form.is_valid():
        subj = form.save()
        messages.success(request, f'Đã thêm môn học "{subj.name}".')
    else:
        messages.error(request, f'Lỗi tạo môn học: {form.errors.as_text()}')
    return redirect('lms:organization_hub')


@login_required
@require_POST
def topic_create(request):
    if not is_lms_teacher(request.user):
        raise PermissionDenied('Chỉ giáo viên mới được thêm Chủ đề.')
    form = TopicForm(request.POST)
    if form.is_valid():
        topic = form.save()
        messages.success(request, f'Đã thêm chủ đề "{topic.name}".')
    else:
        messages.error(request, f'Lỗi tạo chủ đề: {form.errors.as_text()}')
    return redirect('lms:organization_hub')
