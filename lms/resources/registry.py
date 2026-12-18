"""Plugin registry with automatic handler discovery in `lms.resources.handlers`."""

import importlib
import logging
import pkgutil

logger = logging.getLogger(__name__)

RESOURCE_HANDLERS = {}
_DISCOVERED = False


def register_handler(handler_cls):
    """Class decorator to register a BaseResourceHandler subclass."""
    if not getattr(handler_cls, 'code', None):
        raise ValueError(f'Handler {handler_cls.__name__} must define a non-empty `code`.')
    instance = handler_cls()
    RESOURCE_HANDLERS[instance.code] = instance
    return handler_cls


def get_handler(code):
    if not _DISCOVERED:
        autodiscover_handlers()
    return RESOURCE_HANDLERS.get(code)


def list_handlers(category=None):
    if not _DISCOVERED:
        autodiscover_handlers()
    handlers = list(RESOURCE_HANDLERS.values())
    if category:
        handlers = [h for h in handlers if h.category == category]
    return handlers


def autodiscover_handlers():
    """Import every module inside `lms.resources.handlers` so @register_handler decorators run."""
    global _DISCOVERED
    if _DISCOVERED:
        return
    import lms.resources.handlers as handlers_pkg

    for _finder, module_name, is_pkg in pkgutil.iter_modules(handlers_pkg.__path__):
        if module_name.startswith('_') or is_pkg:
            continue
        full_name = f'{handlers_pkg.__name__}.{module_name}'
        try:
            importlib.import_module(full_name)
        except Exception:
            logger.exception('Failed to import LMS resource handler module: %s', full_name)
    _DISCOVERED = True
