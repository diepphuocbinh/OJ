"""Safe integration with CSOJ's built-in judge.models.Notification bell system."""

import logging

logger = logging.getLogger(__name__)


def notify_profiles(profiles, title, body='', url=''):
    """Send in-app CSOJ bell notifications to an iterable of judge.Profile objects (best-effort)."""
    recipients = [p for p in (profiles or []) if p is not None]
    if not recipients:
        return 0
    try:
        from judge.models.notification import make_notification
        make_notification(recipients, title=title[:255], body=body[:1000], url=url[:255])
        return len(recipients)
    except Exception:
        logger.exception('LMS notification dispatch failed for title="%s"', title)
        return 0
