from lms.resources.base import BaseResourceHandler
from lms.resources.registry import (
    RESOURCE_HANDLERS,
    autodiscover_handlers,
    get_handler,
    list_handlers,
    register_handler,
)

__all__ = [
    'BaseResourceHandler',
    'RESOURCE_HANDLERS',
    'register_handler',
    'get_handler',
    'list_handlers',
    'autodiscover_handlers',
]
