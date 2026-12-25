# Make Celery available when Django starts. Import lazily to avoid breaking
# environments where Celery is not installed (e.g., quick local checks).
try:
	from celery_app import celery_app  # noqa
	__all__ = ('celery_app',)
except Exception:
	__all__ = ()