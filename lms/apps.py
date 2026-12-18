from django.apps import AppConfig


class LmsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'lms'
    verbose_name = 'CSOJ LMS'

    def ready(self):
        from lms.resources.registry import autodiscover_handlers
        autodiscover_handlers()
        import lms.signals  # noqa: F401
