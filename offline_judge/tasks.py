from celery import shared_task

from offline_judge.services.exam_packager import build_exam_package
from offline_judge.services.grading import _dispatch_submission_ids_to_bridged


@shared_task
def dispatch_offline_submissions_task(submission_ids, judge_id=None, extra_banned_judges=None):
    return _dispatch_submission_ids_to_bridged(
        submission_ids,
        judge_id=judge_id,
        extra_banned_judges=extra_banned_judges,
    )


@shared_task(ignore_result=True)
def build_exam_package_task(exam_id, actor_id=None, zip_password=''):
    build_exam_package(
        exam_id=exam_id,
        actor_id=actor_id,
        zip_password=zip_password or '',
    )
    return True
