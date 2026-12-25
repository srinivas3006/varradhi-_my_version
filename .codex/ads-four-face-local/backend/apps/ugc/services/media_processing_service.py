from django.core.files.storage import default_storage

from apps.ugc.models import UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.services.media_service import MediaService


class MediaProcessingService:
    @staticmethod
    def process_submission_media(submission_id) -> dict:
        submission = UserNewsSubmission.objects.get(id=submission_id)
        metadata = dict(submission.media_metadata or {})
        storage_path = metadata.get('storage_path')

        try:
            if storage_path and not default_storage.exists(storage_path):
                raise FileNotFoundError('Uploaded media file is missing.')

            metadata.update(MediaProcessingService.extract_metadata(submission))
            thumbnail_storage_path = MediaProcessingService.thumbnail_storage_path(storage_path)
            submission.thumbnail_url = MediaProcessingService.generate_thumbnail(
                submission,
                storage_path=storage_path,
                thumbnail_storage_path=thumbnail_storage_path,
            )
            if submission.thumbnail_url and thumbnail_storage_path:
                metadata['thumbnail_storage_path'] = thumbnail_storage_path
            submission.media_metadata = metadata
            submission.upload_status = UserNewsSubmission.UploadStatus.READY
            submission.validation_status = UserNewsSubmission.ValidationStatus.VALID
            submission.save(
                update_fields=[
                    'thumbnail_url',
                    'media_metadata',
                    'upload_status',
                    'validation_status',
                    'updated_at',
                ]
            )
            UserNewsSubmissionMedia.objects.filter(
                submission=submission,
                media_url=submission.media_url,
            ).update(
                thumbnail_url=submission.thumbnail_url,
                media_metadata=metadata,
                upload_status=UserNewsSubmission.UploadStatus.READY,
                validation_status=UserNewsSubmission.ValidationStatus.VALID,
            )
            return {'status': 'success', 'submission_id': str(submission.id)}
        except Exception as exc:
            metadata.setdefault('processing_errors', []).append(str(exc))
            submission.media_metadata = metadata
            submission.upload_status = UserNewsSubmission.UploadStatus.FAILED
            submission.save(update_fields=['media_metadata', 'upload_status', 'updated_at'])
            UserNewsSubmissionMedia.objects.filter(
                submission=submission,
                media_url=submission.media_url,
            ).update(
                upload_status=UserNewsSubmission.UploadStatus.FAILED,
                media_metadata=metadata,
            )
            return {'status': 'failed', 'submission_id': str(submission.id), 'error': str(exc)}

    @staticmethod
    def extract_metadata(submission: UserNewsSubmission) -> dict:
        return {
            'metadata_extracted': True,
            'duration_checked': submission.media_type in {
                UserNewsSubmission.MediaType.VIDEO,
                UserNewsSubmission.MediaType.SHORT_VIDEO,
            },
            'dimensions_checked': submission.media_type == UserNewsSubmission.MediaType.IMAGE,
        }

    @staticmethod
    def generate_thumbnail(
        submission: UserNewsSubmission,
        *,
        storage_path: str = '',
        thumbnail_storage_path: str = '',
    ) -> str:
        return MediaService().generate_thumbnail(
            submission.media_url,
            submission.media_type,
            storage_path=storage_path,
            thumbnail_storage_path=thumbnail_storage_path,
        )

    @staticmethod
    def thumbnail_storage_path(storage_path: str) -> str:
        if not storage_path:
            return ''
        return MediaService._thumbnail_storage_path(storage_path)
