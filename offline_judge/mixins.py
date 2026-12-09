from functools import wraps

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from offline_judge.bot import can_manage_offline_judge


class OfflineJudgeAccessMixin(LoginRequiredMixin):
    """Restrict access to staff, superusers, or users with offline_judge.manage_exam."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not can_manage_offline_judge(request.user):
            raise PermissionDenied('Bạn không có quyền truy cập phân hệ Chấm bài Offline.')
        return super().dispatch(request, *args, **kwargs)


def offline_judge_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not can_manage_offline_judge(request.user):
            raise PermissionDenied('Bạn không có quyền truy cập phân hệ Chấm bài Offline.')
        return view_func(request, *args, **kwargs)

    return _wrapped
