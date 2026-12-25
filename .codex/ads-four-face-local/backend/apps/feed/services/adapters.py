from __future__ import annotations

from typing import Iterable

from apps.core.share_urls import article_share_url, ugc_share_url
from apps.ugc.identity import public_uploader_avatar_url, public_uploader_display_name


class ArticleAdapter:
    source_type = 'article'

    @classmethod
    def adapt_many(cls, articles: Iterable) -> list[dict]:
        return [cls.adapt(article) for article in articles]

    @staticmethod
    def adapt(article) -> dict:
        created_at = getattr(article, 'published_at', None) or getattr(article, 'created_at', None)
        metadata = getattr(article, 'metadata', None) or {}
        location_tags = getattr(article, 'location_tags', None) or []
        district = getattr(article, 'district', '') or ''
        state = getattr(article, 'state', '') or ''
        village = getattr(article, 'village', None) or metadata.get('village') or ''
        if not village:
            excluded = {str(district).strip().lower(), str(state).strip().lower()}
            for tag in location_tags:
                tag_text = str(tag).strip()
                if tag_text and tag_text.lower() not in excluded:
                    village = tag_text
                    break
        subdistrict = getattr(article, 'subdistrict', None) or metadata.get('subdistrict') or ''
        slug = getattr(article, 'slug', '') or ''
        return {
            'id': str(getattr(article, 'id', '')),
            'type': 'article',
            'title': getattr(article, 'title', '') or '',
            'summary': getattr(article, 'summary', '') or '',
            'thumbnail_url': getattr(article, 'thumbnail_url', '') or '',
            'media_url': '',
            'created_at': created_at,
            'district': district,
            'subdistrict': subdistrict,
            'village': village,
            'state': state,
            'priority_score': float(getattr(article, 'feed_score', getattr(article, 'priority_score', 0)) or 0),
            'source': getattr(article, 'source_name', '') or 'VARADHI News',
            'trust_score': 0,
            'metadata': {
                'slug': slug,
                'share_url': article_share_url(slug) if slug else '',
                'is_breaking': bool(getattr(article, 'is_breaking', False)),
                'is_featured': bool(getattr(article, 'is_featured', False)),
                'is_bookmarked': bool(getattr(article, 'is_bookmarked', False)),
                'language': getattr(article, 'language', '') or '',
                'category_id': str(getattr(article, 'category_id', '') or ''),
                'category_slug': getattr(getattr(article, 'category', None), 'slug', '') or '',
                'source_id': str(getattr(article, 'id', '')),
                'coverage_level': getattr(article, 'coverage_level', '') or '',
            },
        }


class LiveNewsAdapter:
    source_type = 'live'

    @classmethod
    def adapt_many(cls, live_items: Iterable) -> list[dict]:
        return [cls.adapt(item) for item in live_items]

    @staticmethod
    def adapt(item) -> dict:
        created_at = getattr(item, 'updated_at', None) or getattr(item, 'created_at', None)
        return {
            'id': str(getattr(item, 'id', '')),
            'type': 'live',
            'title': getattr(item, 'title', '') or '',
            'summary': getattr(item, 'description', '') or '',
            'thumbnail_url': getattr(item, 'thumbnail_url', '') or '',
            'media_url': getattr(item, 'youtube_url', '') or '',
            'created_at': created_at,
            'district': '',
            'subdistrict': '',
            'village': '',
            'state': '',
            'priority_score': float(getattr(item, 'sort_order', 0) or 0),
            'source': getattr(item, 'channel_name', '') or 'YouTube',
            'trust_score': 0,
            'metadata': {
                'youtube_video_id': getattr(item, 'youtube_video_id', '') or '',
                'channel_name': getattr(item, 'channel_name', '') or '',
                'language': getattr(item, 'language', '') or '',
                'is_live': True,
                'is_breaking': True,
                'source_id': str(getattr(item, 'id', '')),
            },
        }


class UGCAdapter:
    source_type = 'ugc'

    @classmethod
    def adapt_many(cls, submissions: Iterable) -> list[dict]:
        return [cls.adapt(submission) for submission in submissions]

    @staticmethod
    def adapt(submission) -> dict:
        user = getattr(submission, 'user', None)
        profile = getattr(user, 'ugc_profile', None)
        trust_score = int(getattr(profile, 'trust_score', 0) or 0)
        state, district, subdistrict, village = UGCAdapter._location_text(submission)
        return {
            'id': str(getattr(submission, 'id', '')),
            'type': 'ugc',
            'title': getattr(submission, 'title', '') or '',
            'summary': getattr(submission, 'description', '') or '',
            'thumbnail_url': getattr(submission, 'thumbnail_url', '') or '',
            'media_url': getattr(submission, 'media_url', '') or '',
            'created_at': getattr(submission, 'created_at', None),
            'district': district,
            'subdistrict': subdistrict,
            'village': village,
            'state': state,
            'priority_score': float(getattr(submission, 'priority_score', 0) or 0),
            'source': getattr(submission, 'source_type', '') or 'USER_UPLOAD',
            'trust_score': trust_score,
            'uploader': {
                'id': str(getattr(submission, 'user_id', '') or ''),
                'display_name': public_uploader_display_name(user),
                'trust_level': getattr(profile, 'reporter_level', 'NEW_USER'),
                'avatar_url': public_uploader_avatar_url(user),
            },
            'metadata': {
                'media_type': getattr(submission, 'media_type', '') or '',
                'category': getattr(submission, 'category', '') or '',
                'language': getattr(submission, 'language', '') or '',
                'reporter_level': getattr(profile, 'reporter_level', 'NEW_USER'),
                'duplicate_flagged': bool(getattr(submission, 'duplicate_flagged', False)),
                'like_count': int(getattr(submission, 'like_count', 0) or 0),
                'dislike_count': int(getattr(submission, 'dislike_count', 0) or 0),
                'my_reaction': getattr(submission, 'my_reaction', None),
                'is_bookmarked': bool(getattr(submission, 'is_bookmarked', False)),
                'source_id': str(getattr(submission, 'id', '')),
                'share_url': ugc_share_url(getattr(submission, 'id', '')),
            },
        }

    @staticmethod
    def _location_text(submission) -> tuple[str, str, str, str]:
        village_obj = getattr(submission, 'canonical_village', None)
        subdistrict_obj = getattr(submission, 'canonical_subdistrict', None) or getattr(village_obj, 'subdistrict', None)
        district_obj = getattr(submission, 'canonical_district', None) or getattr(subdistrict_obj, 'district', None)
        state_obj = getattr(submission, 'canonical_state', None) or getattr(district_obj, 'state', None)
        return (
            getattr(submission, 'state', '') or getattr(state_obj, 'name_en', '') or '',
            getattr(submission, 'district', '') or getattr(district_obj, 'name_en', '') or '',
            getattr(submission, 'subdistrict', '') or getattr(subdistrict_obj, 'name_en', '') or '',
            getattr(submission, 'village', '') or getattr(village_obj, 'name_en', '') or '',
        )

