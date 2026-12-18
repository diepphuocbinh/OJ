"""Idempotent synchronization between judge (Submission/ContestParticipation) and LMS GradeEntry."""

from decimal import Decimal, ROUND_HALF_UP
import logging

from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from judge.models import Contest, ContestParticipation, Problem, Submission
from lms.models import CourseItem, GradeEntry

logger = logging.getLogger(__name__)


def _quantize(value):
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _effective_config(course_item):
    merged = dict(course_item.resource.config or {})
    merged.update(course_item.config or {})
    return merged


def sync_contest_private_contestants(course_item):
    """Add all targeted active students of `course_item` to a private judge.Contest."""
    if course_item.resource.handler_code != 'vnoj_contest':
        return {'synced': 0, 'contest': None}
    cfg = _effective_config(course_item)
    contest_key = cfg.get('contest_key')
    contest = Contest.objects.filter(key=contest_key).first() if contest_key else None
    if not contest:
        return {'synced': 0, 'contest': None}

    profiles = list(course_item.get_target_profiles())
    if profiles:
        contest.private_contestants.add(*profiles)
    return {'synced': len(profiles), 'contest': contest}


def _compute_problem_grade_for_student(course_item, problem, profile):
    """Recompute a student's score on a vnoj_problem CourseItem idempotently (rejudge-safe)."""
    cfg = _effective_config(course_item)
    window_mode = cfg.get('submission_window_mode', 'any_time')
    formula = cfg.get('scoring_formula', 'proportional')

    qs = Submission.objects.filter(problem=problem, user=profile, status='D')
    if window_mode == 'before_due' and course_item.due_at:
        qs = qs.filter(date__lte=course_item.due_at)
    elif window_mode == 'within_window':
        if course_item.open_at:
            qs = qs.filter(date__gte=course_item.open_at)
        if course_item.due_at:
            qs = qs.filter(date__lte=course_item.due_at)

    subs = list(qs.order_by('date', 'id'))
    if not subs:
        return None

    problem_max = Decimal(str(problem.points or 1))
    if problem_max <= 0:
        problem_max = Decimal('1')

    def sub_raw_score(s):
        if formula == 'binary_ac':
            return problem_max if s.result == 'AC' else Decimal('0')
        if s.points is not None:
            return Decimal(str(s.points))
        if s.case_total and s.case_total > 0 and s.case_points is not None:
            return (Decimal(str(s.case_points)) / Decimal(str(s.case_total))) * problem_max
        return problem_max if s.result == 'AC' else Decimal('0')

    scores = [sub_raw_score(s) for s in subs]
    mode = course_item.scoring_mode or 'highest'
    if mode == 'latest':
        chosen_raw = scores[-1]
        chosen_sub = subs[-1]
    elif mode == 'first':
        chosen_raw = scores[0]
        chosen_sub = subs[0]
    elif mode == 'average':
        chosen_raw = sum(scores) / Decimal(len(scores))
        chosen_sub = subs[-1]
    else:  # highest
        best_idx = max(range(len(scores)), key=lambda i: (scores[i], subs[i].id))
        chosen_raw = scores[best_idx]
        chosen_sub = subs[best_idx]

    ratio = min(Decimal('1'), max(Decimal('0'), chosen_raw / problem_max))
    normalized = _quantize(ratio * course_item.max_score)
    is_late = bool(course_item.due_at and chosen_sub.date and chosen_sub.date > course_item.due_at)

    return {
        'raw_score': _quantize(chosen_raw),
        'max_score': _quantize(problem_max),
        'normalized_score': normalized,
        'status': 'graded',
        'is_late': is_late,
        'completed_at': chosen_sub.date,
        'detail': {
            'problem_code': problem.code,
            'submission_id': chosen_sub.id,
            'result': chosen_sub.result,
            'submission_count': len(subs),
            'scoring_mode': mode,
        },
    }


def _compute_contest_grade_for_student(course_item, contest, profile):
    """Recompute a student's score on a vnoj_contest CourseItem idempotently."""
    cfg = _effective_config(course_item)
    allow_virtual = bool(cfg.get('allow_virtual', False))
    formula = cfg.get('scoring_formula', 'proportional')

    # Exclude spectating (virtual == -1)
    qs = ContestParticipation.objects.filter(contest=contest, user=profile, virtual__gte=0)
    if not allow_virtual:
        qs = qs.filter(virtual=0)

    parts = list(qs.order_by('virtual', 'id'))
    if not parts:
        return None

    # Prefer live participation (virtual == 0), else highest score virtual
    live = [p for p in parts if p.virtual == 0]
    chosen = live[0] if live else max(parts, key=lambda p: (p.score or 0, -p.virtual))

    if chosen.is_disqualified:
        return {
            'raw_score': Decimal('0.00'),
            'max_score': course_item.max_score,
            'normalized_score': Decimal('0.00'),
            'status': 'disqualified',
            'is_late': False,
            'completed_at': chosen.real_start,
            'detail': {
                'contest_key': contest.key,
                'participation_id': chosen.id,
                'virtual': chosen.virtual,
                'is_disqualified': True,
            },
        }

    contest_max = sum(contest.contest_problems.values_list('points', flat=True)) or 1
    contest_max_dec = Decimal(str(contest_max))
    raw_dec = Decimal(str(chosen.score or 0))

    if formula == 'raw_capped':
        normalized = _quantize(min(course_item.max_score, max(Decimal('0'), raw_dec)))
    else:
        ratio = min(Decimal('1'), max(Decimal('0'), raw_dec / contest_max_dec))
        normalized = _quantize(ratio * course_item.max_score)

    return {
        'raw_score': _quantize(raw_dec),
        'max_score': _quantize(contest_max_dec),
        'normalized_score': normalized,
        'status': 'graded',
        'is_late': False,
        'completed_at': chosen.real_start,
        'detail': {
            'contest_key': contest.key,
            'participation_id': chosen.id,
            'virtual': chosen.virtual,
            'cumtime': chosen.cumtime,
        },
    }


def _upsert_grade_entry(course_item, profile, source_type, computed):
    classroom = course_item.classroom
    if not classroom or not computed:
        return None
    entry, _created = GradeEntry.objects.update_or_create(
        course_item=course_item,
        profile=profile,
        defaults={
            'classroom': classroom,
            'source_type': source_type,
            'raw_score': computed['raw_score'],
            'max_score': computed['max_score'],
            'normalized_score': computed['normalized_score'],
            'status': computed['status'],
            'is_late': computed['is_late'],
            'completed_at': computed['completed_at'],
            'synced_at': timezone.now(),
            'detail': computed['detail'],
        },
    )
    return entry


def sync_submission_to_lms(submission):
    """Signal handler target: sync a judged judge.Submission into all matching CourseItems."""
    if not submission or submission.status != 'D':
        return 0
    ct = ContentType.objects.get_for_model(Problem)
    items = CourseItem.objects.filter(
        resource__handler_code='vnoj_problem',
        resource__content_type=ct,
        resource__object_id=submission.problem_id,
        module__course__classroom__isnull=False,
        module__course__classroom__is_archived=False,
    ).select_related('resource', 'module__course__classroom')

    updated = 0
    for item in items:
        classroom = item.classroom
        if not classroom.enrollments.filter(profile_id=submission.user_id, role='student', status='active').exists():
            continue
        if not item.is_profile_targeted(submission.user):
            continue
        computed = _compute_problem_grade_for_student(item, submission.problem, submission.user)
        if computed:
            _upsert_grade_entry(item, submission.user, 'vnoj_problem', computed)
            updated += 1
    return updated


def sync_participation_to_lms(participation):
    """Signal handler target: sync a judge.ContestParticipation into matching CourseItems."""
    if not participation or participation.virtual < 0:
        return 0
    ct = ContentType.objects.get_for_model(Contest)
    items = CourseItem.objects.filter(
        resource__handler_code='vnoj_contest',
        resource__content_type=ct,
        resource__object_id=participation.contest_id,
        module__course__classroom__isnull=False,
        module__course__classroom__is_archived=False,
    ).select_related('resource', 'module__course__classroom')

    updated = 0
    for item in items:
        classroom = item.classroom
        if not classroom.enrollments.filter(profile_id=participation.user_id, role='student', status='active').exists():
            continue
        if not item.is_profile_targeted(participation.user):
            continue
        computed = _compute_contest_grade_for_student(item, participation.contest, participation.user)
        if computed:
            _upsert_grade_entry(item, participation.user, 'vnoj_contest', computed)
            updated += 1
    return updated


def reconcile_course_item(course_item):
    """Manual/bulk idempotent resync for a vnoj_problem or vnoj_contest CourseItem."""
    handler_code = course_item.resource.handler_code
    cfg = _effective_config(course_item)
    profiles = list(course_item.get_target_profiles())
    synced = 0

    if handler_code == 'vnoj_problem':
        problem = Problem.objects.filter(code=cfg.get('problem_code')).first()
        if not problem:
            return 0
        for profile in profiles:
            computed = _compute_problem_grade_for_student(course_item, problem, profile)
            if computed:
                _upsert_grade_entry(course_item, profile, 'vnoj_problem', computed)
                synced += 1
    elif handler_code == 'vnoj_contest':
        contest = Contest.objects.filter(key=cfg.get('contest_key')).first()
        if not contest:
            return 0
        if cfg.get('auto_sync_private_contestants', True) and contest.is_private:
            sync_contest_private_contestants(course_item)
        for profile in profiles:
            computed = _compute_contest_grade_for_student(course_item, contest, profile)
            if computed:
                _upsert_grade_entry(course_item, profile, 'vnoj_contest', computed)
                synced += 1

    return synced
