"""Prerequisite chain validation (DFS cycle detection) and runtime unlock checks."""

from decimal import Decimal

from lms.models import GradeEntry, Prerequisite, PrerequisiteOverride, ReadingLog


def detect_prerequisite_cycle(course_item, required_item):
    """Return True if adding edge (course_item depends on required_item) introduces a cycle."""
    if course_item.pk == required_item.pk:
        return True

    course_id = course_item.module.course_id
    adj = {}
    for cid, rid in Prerequisite.objects.filter(
        course_item__module__course_id=course_id,
    ).values_list('course_item_id', 'required_item_id'):
        adj.setdefault(cid, set()).add(rid)

    # Check whether `required_item` can already reach `course_item` via existing dependencies
    visited = set()
    stack = [required_item.pk]
    while stack:
        node = stack.pop()
        if node == course_item.pk:
            return True
        if node in visited:
            continue
        visited.add(node)
        stack.extend(adj.get(node, ()))
    return False


def check_item_unlocked(profile, course_item):
    """Check if `profile` satisfies all prerequisites for `course_item`.

    Returns:
        tuple[bool, list[dict]]: (is_unlocked, list of unmet prerequisite descriptions)
    """
    if not profile:
        return False, [{'reason': 'Cần đăng nhập để truy cập bài học.'}]

    if PrerequisiteOverride.objects.filter(course_item=course_item, profile=profile).exists():
        return True, []

    prereqs = list(
        course_item.prerequisites.select_related('required_item', 'required_item__resource')
    )
    if not prereqs:
        return True, []

    req_ids = [p.required_item_id for p in prereqs]
    grades = {
        g.course_item_id: g
        for g in GradeEntry.objects.filter(course_item_id__in=req_ids, profile=profile)
    }
    readings = {
        r.course_item_id: r
        for r in ReadingLog.objects.filter(course_item_id__in=req_ids, profile=profile)
    }

    unmet = []
    for prereq in prereqs:
        req = prereq.required_item
        grade = grades.get(req.pk)
        reading = readings.get(req.pk)
        threshold = prereq.threshold or Decimal('0')

        if prereq.rule_type == 'completed':
            ok = bool(grade and grade.status in ('submitted', 'graded'))
            if not ok and reading and reading.completion_pct >= Decimal('100'):
                ok = True
            if not ok:
                unmet.append({
                    'required_item': req,
                    'rule_type': prereq.rule_type,
                    'reason': f'Cần hoàn thành "{req.display_title}" trước.',
                })
        elif prereq.rule_type == 'min_score_pct':
            pct = Decimal('0')
            if grade and grade.final_score is not None and req.max_score and req.max_score > 0:
                pct = (grade.final_score / req.max_score) * Decimal('100')
            if pct < threshold:
                unmet.append({
                    'required_item': req,
                    'rule_type': prereq.rule_type,
                    'reason': (
                        f'Cần đạt tối thiểu {threshold:.0f}% điểm ở "{req.display_title}" '
                        f'(hiện tại: {pct:.0f}%).'
                    ),
                })
        elif prereq.rule_type == 'min_reading_pct':
            pct = reading.completion_pct if reading else Decimal('0')
            if pct < threshold:
                unmet.append({
                    'required_item': req,
                    'rule_type': prereq.rule_type,
                    'reason': (
                        f'Cần đọc tối thiểu {threshold:.0f}% tài liệu "{req.display_title}" '
                        f'(hiện tại: {pct:.0f}%).'
                    ),
                })

    return len(unmet) == 0, unmet
