from __future__ import annotations

from contextlib import contextmanager

from django.db import transaction


@contextmanager
def transaction_guard():
    """Compatibility wrapper around transaction.atomic()."""
    with transaction.atomic():
        yield


def safe_bulk_upsert(callback, *args, **kwargs):
    """Run the existing native upsert callback without changing behavior."""
    return callback(*args, **kwargs)


def safe_fallback_save(callback, *args, **kwargs):
    """Run the existing fallback save callback without changing behavior."""
    return callback(*args, **kwargs)