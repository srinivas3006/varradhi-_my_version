from django.db import models

# Create your models here.


class RetentionPolicy(models.Model):
	"""Client-configurable retention and cleanup policy.

	Only one active policy should exist. Saving a policy with `active=True`
	will deactivate other policies and ensure a django-celery-beat PeriodicTask
	is created/updated for the cleanup job based on `cleanup_interval_minutes`.
	"""
	live_video_retention_hours = models.PositiveIntegerField(default=72)
	shorts_retention_days = models.PositiveIntegerField(default=7)
	latest_video_retention_days = models.PositiveIntegerField(default=14)
	trending_video_retention_days = models.PositiveIntegerField(default=30)
	article_retention_days = models.PositiveIntegerField(default=90)

	cleanup_interval_minutes = models.PositiveIntegerField(default=60)

	enable_live_cleanup = models.BooleanField(default=True)
	enable_video_cleanup = models.BooleanField(default=True)
	enable_article_cleanup = models.BooleanField(default=True)
	enable_cache_cleanup = models.BooleanField(default=True)
	enable_db_optimization = models.BooleanField(default=False)

	batch_delete_size = models.PositiveIntegerField(default=500)
	dry_run_mode = models.BooleanField(default=True, help_text='If true, log deletions but do not actually delete')

	# Cache settings (in seconds)
	feed_cache_ttl_seconds = models.PositiveIntegerField(default=60)
	shorts_cache_ttl_seconds = models.PositiveIntegerField(default=60)
	cache_invalidation_frequency_minutes = models.PositiveIntegerField(default=60)

	active = models.BooleanField(default=True, db_index=True)

	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		verbose_name = 'Retention Policy'
		verbose_name_plural = 'Retention Policies'

	def __str__(self) -> str:
		return f'RetentionPolicy(active={self.active}, updated_at={self.updated_at})'

	@classmethod
	def get_active(cls):
		try:
			return cls.objects.filter(active=True).order_by('-updated_at').first()
		except Exception:
			return None

	def save(self, *args, **kwargs):
		# Enforce single active policy
		if self.active:
			try:
				RetentionPolicy.objects.filter(active=True).exclude(pk=getattr(self, 'pk', None)).update(active=False)
			except Exception:
				pass
		super().save(*args, **kwargs)
		# Try to upsert celery beat periodic task (best-effort; guarded)
		try:
			from django_celery_beat.models import IntervalSchedule, PeriodicTask
			# create or get interval schedule
			minutes = max(1, int(self.cleanup_interval_minutes or 60))
			schedule, _ = IntervalSchedule.objects.get_or_create(every=minutes, period=IntervalSchedule.MINUTES)
			task_name = 'apps.core.tasks.run_retention_cleanup'
			pt, created = PeriodicTask.objects.get_or_create(name='retention-cleanup', defaults={'interval': schedule, 'task': task_name, 'enabled': bool(self.active)})
			if not created:
				pt.interval = schedule
				pt.enabled = bool(self.active)
				pt.task = task_name
				pt.save()
		except Exception:
			# Do not raise during save — scheduling is best-effort
			pass
