"""Version only the Top Stories ranking cache after committed content changes."""
import logging
from uuid import uuid4

from django.core.cache import cache

VERSION_KEY = 'feed:top-stories:version'


def invalidate_top_stories():
    try:
        cache.set(VERSION_KEY, uuid4().hex, timeout=None)
    except Exception:
        logging.getLogger(__name__).exception('Failed invalidating Top Stories cache')
