"""Safe shortcode renderer for [[res:ID]], [[quiz:ID]], [[problem:CODE]] with permission checks & XSS sanitization."""

import re

import bleach
from django.urls import reverse
from django.utils.html import escape
from django.utils.safestring import mark_safe

from judge.models import Problem
from lms.models import CourseItem, Resource
from lms.permissions import can_access_course_item, can_view_resource


SHORTCODE_RE = re.compile(r'\[\[(res|quiz|problem):([A-Za-z0-9_-]+)\]\]')

SAFE_TAGS = ['p', 'br', 'strong', 'b', 'em', 'i', 'u', 'code', 'pre', 'ul', 'ol', 'li', 'a', 'blockquote', 'span', 'div']
SAFE_ATTRS = {'a': ['href', 'title', 'target', 'rel']}


def _render_card(icon, color, badge, title, href):
    return (
        f'<span class="lms-shortcode-card" style="display:inline-flex; align-items:center; gap:6px; '
        f'padding:3px 9px; margin:2px 0; border:1px solid {color}; border-radius:6px; font-size:0.9em;">'
        f'<i class="fa {icon}" style="color:{color};"></i>'
        f'<span style="font-size:0.8em; font-weight:600; color:{color};">{escape(badge)}</span>'
        f'<a href="{escape(href)}" style="font-weight:600; text-decoration:none;">{escape(title)}</a>'
        f'</span>'
    )


def render_lms_shortcodes(raw_text, user, classroom=None):
    """Sanitize raw text with bleach, then expand permitted shortcodes into safe HTML cards."""
    if not raw_text:
        return mark_safe('')

    cleaned = bleach.clean(raw_text, tags=SAFE_TAGS, attributes=SAFE_ATTRS, strip=True)
    cleaned = cleaned.replace('\n', '<br>')

    def _replace(match):
        kind, ident = match.group(1), match.group(2)

        if kind == 'problem':
            prob = Problem.objects.filter(code=ident).first()
            if not prob:
                return ''
            # Only show public problems or problems editable by staff/user
            if not prob.is_public and not (user and (user.is_superuser or user.is_staff)):
                return ''
            href = reverse('problem_detail', args=[prob.code])
            return _render_card('fa-code', '#059669', 'CSOJ', f'{prob.code} - {prob.name}', href)

        if kind in ('res', 'quiz') and ident.isdigit():
            res_id = int(ident)
            res = Resource.objects.filter(pk=res_id).first()
            if not res:
                return ''
            if kind == 'quiz' and res.handler_code != 'quiz':
                return ''

            # Prefer linking to the matching CourseItem inside the current classroom if student/member has access
            if classroom:
                ci = CourseItem.objects.filter(
                    module__course=classroom.course, resource=res,
                ).first()
                if ci and can_access_course_item(user, ci):
                    handler = res.get_handler()
                    return _render_card(
                        handler.icon if handler else 'fa-file-o',
                        handler.color if handler else '#2563eb',
                        handler.label if handler else res.handler_code,
                        ci.display_title,
                        reverse('lms:course_item_play', args=[ci.id]),
                    )

            # Fallback for teachers viewing in Library
            if can_view_resource(user, res):
                handler = res.get_handler()
                return _render_card(
                    handler.icon if handler else 'fa-file-o',
                    handler.color if handler else '#2563eb',
                    handler.label if handler else res.handler_code,
                    res.title,
                    reverse('lms:library_detail', args=[res.id]),
                )
            return ''

        return ''

    rendered = SHORTCODE_RE.sub(_replace, cleaned)
    return mark_safe(rendered)
