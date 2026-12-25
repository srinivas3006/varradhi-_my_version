from django.db import transaction
from django.utils import timezone

from apps.core.utils.logging import structured_log
from apps.ugc.models import ModerationLog, UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.services.media_service import MediaService


class LastMediaItemError(ValueError):
    pass


class MediaReplacementError(ValueError):
    def __init__(self, message, *, errors=None):
        super().__init__(message)
        self.errors = errors or []


class AdminMediaService:
    @staticmethod
    def replace(submission_id, file_obj, *, thumbnail=None, admin_user=None, notes='') -> UserNewsSubmission:
        try:
            submission = UserNewsSubmission.objects.get(pk=submission_id)
        except UserNewsSubmission.DoesNotExist:
            raise

        media_type = AdminMediaService._media_type_for(file_obj)
        if not media_type:
            raise MediaReplacementError('Unsupported media type.')

        media_service = MediaService()
        uploaded_paths = []
        replacement_committed = False
        try:
            result = media_service.upload_media(submission, file_obj, media_type)
            if not result.validation.valid:
                raise MediaReplacementError('Media validation failed.', errors=result.validation.errors)
            AdminMediaService._append_storage_paths(uploaded_paths, result.metadata)

            metadata = dict(result.metadata or {})
            thumbnail_url = result.url if media_type == UserNewsSubmission.MediaType.IMAGE else ''
            if thumbnail:
                thumbnail_result = media_service.upload_media(
                    submission,
                    thumbnail,
                    UserNewsSubmission.MediaType.IMAGE,
                )
                if not thumbnail_result.validation.valid:
                    raise MediaReplacementError(
                        'Thumbnail validation failed.',
                        errors=thumbnail_result.validation.errors,
                    )
                AdminMediaService._append_storage_paths(uploaded_paths, thumbnail_result.metadata)
                thumbnail_url = thumbnail_result.url
                metadata['thumbnail_storage_path'] = (thumbnail_result.metadata or {}).get('storage_path', '')
            elif media_type == UserNewsSubmission.MediaType.VIDEO:
                storage_path = metadata.get('storage_path', '')
                thumbnail_storage_path = MediaService._thumbnail_storage_path(storage_path) if storage_path else ''
                thumbnail_url = media_service.generate_thumbnail(
                    result.url,
                    media_type,
                    storage_path=storage_path,
                    thumbnail_storage_path=thumbnail_storage_path,
                )
                if not thumbnail_url:
                    raise MediaReplacementError('Video thumbnail generation failed.')
                metadata['thumbnail_storage_path'] = thumbnail_storage_path
                uploaded_paths.append(thumbnail_storage_path)

            with transaction.atomic():
                submission = UserNewsSubmission.objects.select_for_update().get(pk=submission_id)
                original_url = submission.original_media_url or submission.media_url
                content_type = (
                    UserNewsSubmission.ContentType.IMAGE
                    if media_type == UserNewsSubmission.MediaType.IMAGE
                    else UserNewsSubmission.ContentType.VIDEO
                )

                submission.media_items.all().delete()
                UserNewsSubmissionMedia.objects.create(
                    submission=submission,
                    media_type=media_type,
                    media_url=result.url,
                    thumbnail_url=thumbnail_url,
                    original_media_url=original_url,
                    branded_media_url=result.url,
                    media_metadata=metadata,
                    upload_status=UserNewsSubmission.UploadStatus.READY,
                    validation_status=UserNewsSubmission.ValidationStatus.VALID,
                    sort_order=0,
                    is_primary=True,
                )

                submission.content_type = content_type
                submission.media_url = result.url
                submission.thumbnail_url = thumbnail_url
                submission.media_type = media_type
                submission.media_metadata = metadata
                submission.original_media_url = original_url
                submission.branded_media_url = result.url
                submission.branded_media_metadata = metadata
                submission.branded_at = timezone.now()
                submission.branded_by = admin_user
                submission.upload_status = UserNewsSubmission.UploadStatus.READY
                submission.validation_status = UserNewsSubmission.ValidationStatus.VALID
                if notes:
                    submission.admin_notes = notes
                submission.save(update_fields=[
                    'content_type',
                    'media_url',
                    'thumbnail_url',
                    'media_type',
                    'media_metadata',
                    'original_media_url',
                    'branded_media_url',
                    'branded_media_metadata',
                    'branded_at',
                    'branded_by',
                    'upload_status',
                    'validation_status',
                    'admin_notes',
                    'updated_at',
                ])
                ModerationLog.objects.create(
                    submission=submission,
                    admin_user=admin_user if getattr(admin_user, 'is_authenticated', True) else None,
                    action=ModerationLog.Action.REPLACE_MEDIA,
                    old_status=submission.status,
                    new_status=submission.status,
                    notes=notes or 'Primary media replaced.',
                )
            replacement_committed = True

            structured_log(
                'info',
                'ugc_admin_media_replaced',
                submission_id=str(submission.pk),
                media_type=media_type,
                admin_user_id=str(getattr(admin_user, 'id', '') or ''),
            )
            return submission
        except Exception:
            if not replacement_committed:
                for storage_path in set(filter(None, uploaded_paths)):
                    media_service.delete_media(storage_path)
            raise

    @staticmethod
    def _media_type_for(file_obj):
        content_type = (getattr(file_obj, 'content_type', '') or '').lower()
        if content_type.startswith('image/'):
            return UserNewsSubmission.MediaType.IMAGE
        if content_type.startswith('video/'):
            return UserNewsSubmission.MediaType.VIDEO
        return ''

    @staticmethod
    def _append_storage_paths(paths, metadata):
        metadata = metadata or {}
        paths.extend(filter(None, [metadata.get('storage_path'), metadata.get('thumbnail_storage_path')]))

    @staticmethod
    @transaction.atomic
    def remove(submission_id, media_item_id, *, admin_user=None, notes='') -> UserNewsSubmission:
        submission = UserNewsSubmission.objects.select_for_update().get(pk=submission_id)
        media_items = list(
            UserNewsSubmissionMedia.objects.select_for_update()
            .filter(submission=submission)
            .order_by('sort_order', 'created_at', 'id')
        )
        media_item = next((item for item in media_items if item.pk == media_item_id), None)
        if media_item is None:
            raise UserNewsSubmissionMedia.DoesNotExist
        if len(media_items) == 1:
            raise LastMediaItemError('The last media item cannot be removed from a media submission.')

        removed_was_primary = media_item.is_primary
        remaining = [item for item in media_items if item is not media_item]
        storage_paths = AdminMediaService._storage_paths(media_item)
        media_item.delete()

        primary = next((item for item in remaining if item.is_primary), None)
        if removed_was_primary or primary is None:
            primary = remaining[0]
            UserNewsSubmissionMedia.objects.filter(submission=submission).update(is_primary=False)
            UserNewsSubmissionMedia.objects.filter(pk=primary.pk).update(is_primary=True)
            primary.is_primary = True

        AdminMediaService._sync_submission(submission, primary)
        ModerationLog.objects.create(
            submission=submission,
            admin_user=admin_user if getattr(admin_user, 'is_authenticated', True) else None,
            action=ModerationLog.Action.REMOVE_MEDIA,
            old_status=submission.status,
            new_status=submission.status,
            notes=notes or f'Removed media item {media_item_id}.',
        )
        structured_log(
            'info',
            'ugc_admin_media_removed',
            submission_id=str(submission.pk),
            media_item_id=str(media_item_id),
            replacement_primary_id=str(primary.pk),
            admin_user_id=str(getattr(admin_user, 'id', '') or ''),
        )
        for provider, storage_path in storage_paths:
            if AdminMediaService._storage_path_is_referenced(submission, storage_path):
                continue
            transaction.on_commit(
                lambda provider=provider, storage_path=storage_path: MediaService(provider).delete_media(storage_path),
                robust=True,
            )
        return submission

    @staticmethod
    def _sync_submission(submission, primary):
        submission.content_type = (
            UserNewsSubmission.ContentType.IMAGE
            if primary.media_type == UserNewsSubmission.MediaType.IMAGE
            else UserNewsSubmission.ContentType.VIDEO
        )
        submission.media_url = primary.media_url
        submission.thumbnail_url = primary.thumbnail_url
        submission.media_type = primary.media_type
        submission.media_metadata = primary.media_metadata or {}
        submission.original_media_url = primary.original_media_url or primary.media_url
        submission.branded_media_url = primary.branded_media_url
        submission.upload_status = primary.upload_status
        submission.validation_status = primary.validation_status
        update_fields = [
            'content_type',
            'media_url',
            'thumbnail_url',
            'media_type',
            'media_metadata',
            'original_media_url',
            'branded_media_url',
            'upload_status',
            'validation_status',
            'updated_at',
        ]
        if not primary.branded_media_url:
            submission.branded_media_metadata = {}
            submission.branded_at = None
            submission.branded_by = None
            update_fields.extend(['branded_media_metadata', 'branded_at', 'branded_by'])
        submission.save(update_fields=update_fields)

    @staticmethod
    def _storage_paths(media_item):
        metadata = media_item.media_metadata or {}
        provider = metadata.get('provider') or None
        return [
            (provider, path)
            for path in {
                metadata.get('storage_path'),
                metadata.get('thumbnail_storage_path'),
            }
            if path
        ]

    @staticmethod
    def _storage_path_is_referenced(submission, storage_path):
        if storage_path in {
            (submission.media_metadata or {}).get('storage_path'),
            (submission.media_metadata or {}).get('thumbnail_storage_path'),
        }:
            return True
        return submission.media_items.filter(media_metadata__storage_path=storage_path).exists() or submission.media_items.filter(
            media_metadata__thumbnail_storage_path=storage_path
        ).exists()
