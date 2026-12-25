from apps.ugc.models import UserNewsSubmission
from apps.ugc.services.media_processing_service import MediaProcessingService
from apps.ugc.services.media_service import MediaService


class MediaCleanupService:
    @staticmethod
    def delete_orphan_uploads(dry_run: bool = True) -> dict:
        return {'dry_run': dry_run, 'deleted': 0, 'candidates': 0}

    @staticmethod
    def retry_failed_processing(dry_run: bool = True) -> dict:
        submissions = UserNewsSubmission.objects.filter(
            upload_status=UserNewsSubmission.UploadStatus.FAILED,
            media_metadata__storage_path__isnull=False,
        )
        count = submissions.count()
        if not dry_run:
            for submission in submissions:
                MediaProcessingService.process_submission_media(submission.id)
        return {'dry_run': dry_run, 'retried': 0 if dry_run else count, 'candidates': count}

    @staticmethod
    def cleanup_rejected_content_media(dry_run: bool = True) -> dict:
        submissions = UserNewsSubmission.objects.filter(
            status=UserNewsSubmission.Status.REJECTED,
            media_metadata__storage_path__isnull=False,
        )
        candidates = submissions.count()
        deleted = 0
        if not dry_run:
            media_service = MediaService()
            for submission in submissions:
                storage_path = (submission.media_metadata or {}).get('storage_path')
                media_service.delete_media(storage_path)
                submission.media_url = ''
                submission.thumbnail_url = ''
                submission.media_metadata = {}
                submission.upload_status = UserNewsSubmission.UploadStatus.PENDING
                submission.save(
                    update_fields=['media_url', 'thumbnail_url', 'media_metadata', 'upload_status', 'updated_at']
                )
                deleted += 1
        return {'dry_run': dry_run, 'deleted': deleted, 'candidates': candidates}
