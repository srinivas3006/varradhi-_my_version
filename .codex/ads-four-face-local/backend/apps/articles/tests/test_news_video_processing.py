from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.articles.models import NewsVideo
from apps.articles.serializers import AdminNewsVideoSerializer
from apps.articles.services.video_processing_service import NewsVideoProcessingService


pytestmark = pytest.mark.django_db


def _tiny_mp4(name='clip.mp4'):
    return SimpleUploadedFile(
        name,
        b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 128,
        content_type='video/mp4',
    )


def test_news_video_processing_extracts_duration_and_thumbnail(monkeypatch):
    video = NewsVideo.objects.create(
        title='Uploaded short video',
        video_file=_tiny_mp4(),
        is_short=True,
        channel_name='VARADHI',
    )

    def fake_run(command, check, capture_output, text, timeout):
        executable = Path(command[0]).name
        if executable == 'ffprobe':
            return SimpleNamespace(stdout='42.4\n', stderr='')
        if executable == 'ffmpeg':
            Path(command[-1]).write_bytes(b'fake-jpeg-bytes')
            return SimpleNamespace(stdout='', stderr='')
        raise AssertionError(f'unexpected command: {command}')

    monkeypatch.setattr('apps.articles.services.video_processing_service.subprocess.run', fake_run)

    result = NewsVideoProcessingService.process_news_video(video)

    video.refresh_from_db()
    assert result['processed'] is True
    assert result['duration_seconds'] == 42
    assert result['thumbnail_generated'] is True
    assert video.duration_seconds == 42
    assert video.thumbnail_file.name
    assert video.thumbnail_url


def test_admin_news_video_serializer_enqueues_processing_for_uploaded_video(monkeypatch, django_capture_on_commit_callbacks):
    calls = []

    class FakeTask:
        @staticmethod
        def apply_async(args=None, kwargs=None, queue=None):
            calls.append({'args': args, 'kwargs': kwargs, 'queue': queue})

    monkeypatch.setattr('apps.articles.tasks.process_news_video_metadata', FakeTask)

    serializer = AdminNewsVideoSerializer(data={
        'title': 'Admin uploaded reel',
        'video_upload': _tiny_mp4(),
        'is_short': True,
        'language': 'te',
    })
    assert serializer.is_valid(), serializer.errors

    with django_capture_on_commit_callbacks(execute=True):
        video = serializer.save(channel_name='VARADHI')

    assert video.video_file
    assert calls == [{
        'args': [str(video.id)],
        'kwargs': {'force_thumbnail': False},
        'queue': 'default',
    }]
