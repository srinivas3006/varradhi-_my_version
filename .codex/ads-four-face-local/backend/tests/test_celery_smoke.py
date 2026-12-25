import pytest


def test_celery_tasks_import_and_eager_execution(monkeypatch):
    """Smoke test: verify tasks import and run in eager mode (CI settings)."""
    try:
        from apps.articles.services.livenews_service import LiveNewsService
        from apps.articles.services.video_task_service import VideoTaskService
        from apps.articles.tasks import (
            fetch_latest_news_videos,
            fetch_live_news,
            fetch_youtube_shorts,
        )
    except Exception as e:
        pytest.fail(f"Failed importing tasks: {e}")

    monkeypatch.setattr(VideoTaskService, 'run_youtube_shorts', lambda self, task_self=None: {'status': 'ok'})
    monkeypatch.setattr(VideoTaskService, 'run_latest_news_videos', lambda self, task_self=None: {'status': 'ok'})
    monkeypatch.setattr(LiveNewsService, 'run', lambda self, task_self=None: {'status': 'ok'})

    # Call tasks via .delay() - CI test settings set Celery to eager mode.
    try:
        fetch_youtube_shorts.delay()
        fetch_latest_news_videos.delay()
        fetch_live_news.delay()
    except Exception as e:
        pytest.fail(f"Task execution in eager mode failed: {e}")
