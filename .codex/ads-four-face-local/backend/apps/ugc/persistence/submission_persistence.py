from django.db import transaction

from apps.locations.services.location_reference_service import LocationReferenceService
from apps.locations.services.location_resolver_service import LocationResolverService

from django.conf import settings
from rest_framework import serializers

from apps.ugc.models import UserNewsSubmission, UserNewsSubmissionMedia


class SubmissionPersistence:
    @staticmethod
    @transaction.atomic
    def create_submission(user, data: dict) -> UserNewsSubmission:
        canonical_data = SubmissionPersistence._canonical_location_data(data)
        media_items = data.get('media_items') or []
        max_items = int(getattr(settings, 'UGC_MAX_MEDIA_ITEMS', 10) or 10)
        if len(media_items) > max_items:
            raise serializers.ValidationError({
                'media_items': f'UGC submission can contain at most {max_items} media items.'
            })
        primary_media = SubmissionPersistence._primary_media(data, media_items)
        submission = UserNewsSubmission.objects.create(
            user=user,
            mobile=data['mobile'],
            title=data['title'],
            description=data['description'],
            category=data.get('category', ''),
            language=data.get('language', 'te'),
            content_type=data['content_type'],
            media_url=primary_media.get('media_url', ''),
            thumbnail_url=primary_media.get('thumbnail_url', ''),
            media_type=primary_media.get('media_type', ''),
            location_lat=data['location_lat'],
            location_lon=data['location_lon'],
            village=data.get('village', ''),
            subdistrict=data.get('subdistrict', ''),
            district=data.get('district', ''),
            state=data.get('state', ''),
            canonical_state=canonical_data.get('canonical_state'),
            canonical_district=canonical_data.get('canonical_district'),
            canonical_subdistrict=canonical_data.get('canonical_subdistrict'),
            canonical_village=canonical_data.get('canonical_village'),
            country=data.get('country', ''),
            status=UserNewsSubmission.Status.PENDING,
            source_type=UserNewsSubmission.SourceType.USER_UPLOAD,
            mobile_verified=True,
            duplicate_score=data.get('duplicate_score', 0),
            duplicate_matches=data.get('duplicate_matches', []),
            duplicate_flagged=bool(data.get('duplicate_flagged', False)),
        )
        SubmissionPersistence._create_media_items(submission, data, media_items)
        return submission

    @staticmethod
    def _primary_media(data: dict, media_items: list[dict]) -> dict:
        if media_items:
            primary = next((item for item in media_items if item.get('is_primary')), media_items[0])
            media_url = primary.get('media_url') or ''
            return {
                'media_url': media_url,
                'thumbnail_url': primary.get('thumbnail_url') or (
                    media_url if primary.get('media_type') == UserNewsSubmission.MediaType.IMAGE else ''
                ),
                'media_type': primary.get('media_type') or '',
            }
        return {
            'media_url': data.get('media_url', ''),
            'thumbnail_url': data.get('thumbnail_url', ''),
            'media_type': data.get('content_type') if data.get('content_type') in UserNewsSubmission.MediaType.values else '',
        }

    @staticmethod
    def _create_media_items(submission: UserNewsSubmission, data: dict, media_items: list[dict]) -> None:
        rows = []
        if media_items:
            for index, item in enumerate(media_items):
                media_url = item.get('media_url') or ''
                rows.append(UserNewsSubmissionMedia(
                    submission=submission,
                    media_type=item['media_type'],
                    media_url=media_url,
                    thumbnail_url=item.get('thumbnail_url') or (
                        media_url if item['media_type'] == UserNewsSubmission.MediaType.IMAGE else ''
                    ),
                    original_media_url=media_url,
                    sort_order=item.get('sort_order', index),
                    is_primary=bool(item.get('is_primary', False)),
                ))
            if not any(row.is_primary for row in rows):
                rows[0].is_primary = True
        elif data.get('media_url'):
            rows.append(UserNewsSubmissionMedia(
                submission=submission,
                media_type=submission.media_type or UserNewsSubmission.MediaType.IMAGE,
                media_url=data['media_url'],
                thumbnail_url=data.get('thumbnail_url', ''),
                original_media_url=data['media_url'],
                sort_order=0,
                is_primary=True,
            ))
        if rows:
            UserNewsSubmissionMedia.objects.bulk_create(rows)

    @staticmethod
    def _canonical_location_data(data: dict) -> dict:
        legacy = {
            'state': data.get('state', ''),
            'district': data.get('district', ''),
            'subdistrict': data.get('subdistrict', ''),
            'village': data.get('village', ''),
        }
        if not any(str(value or '').strip() for value in legacy.values()):
            return {}
        try:
            resolution = LocationResolverService().resolve_legacy(legacy)
            if not resolution.resolved or resolution.confidence < 0.9:
                return {}
            payload = resolution.canonical_payload()
            canonical = LocationReferenceService.validate_values(
                state=payload.get('canonical_state'),
                district=payload.get('canonical_district'),
                subdistrict=payload.get('canonical_subdistrict'),
                village=payload.get('canonical_village'),
            )
            return {
                'canonical_state': canonical.state if canonical.state and not any([canonical.district, canonical.subdistrict, canonical.village]) else None,
                'canonical_district': canonical.district if canonical.district and not any([canonical.subdistrict, canonical.village]) else None,
                'canonical_subdistrict': canonical.subdistrict if canonical.subdistrict and not canonical.village else None,
                'canonical_village': canonical.village,
            }
        except Exception:
            return {}


