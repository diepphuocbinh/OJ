from functools import wraps

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def can_manage_official_contests(user):
    """Global permission to access /official-contest/ management panel."""
    if not user or not user.is_authenticated:
        return False
    return bool(
        user.is_superuser
        or user.is_staff
        or user.has_perm('official_contest.manage_official_contest')
        or user.has_perm('judge.edit_all_contest')
        or user.has_perm('judge.edit_own_contest')
    )


def can_manage_specific_official_contest(user, contest):
    """Permission to manage a specific OfficialContestConfig & its Proctor Dashboard."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff or user.has_perm('official_contest.manage_official_contest'):
        return True
    return contest.is_editable_by(user)


class OfficialContestAccessMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not can_manage_official_contests(request.user):
            raise PermissionDenied('Bạn không có quyền truy cập phân hệ Kỳ thi chính thức.')
        return super().dispatch(request, *args, **kwargs)


def official_contest_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not can_manage_official_contests(request.user):
            raise PermissionDenied('Bạn không có quyền truy cập phân hệ Kỳ thi chính thức.')
        return view_func(request, *args, **kwargs)

    return _wrapped
