"""Location filtering and cache scoping for video feeds."""

import re

from django.db.models import Q

from .models import NewsVideo


def video_location_context(request):
    return {
        'scope': request.query_params.get('scope', 'main'),
        'state': request.query_params.get('state') or '',
        'district': request.query_params.get('district') or request.query_params.get('city') or '',
        'city': request.query_params.get('city') or '',
        'subdistrict': request.query_params.get('subdistrict') or '',
        'village': request.query_params.get('village') or '',
    }


def apply_video_local_scope(qs, location: dict):
    scope = (location.get('scope') or 'main').strip().lower()
    if scope != 'local':
        return apply_video_coverage_scope(qs, location)
    state = (location.get('state') or '').strip()
    district = (location.get('district') or '').strip()
    city = (location.get('city') or '').strip()
    subdistrict = (location.get('subdistrict') or '').strip()
    village = (location.get('village') or '').strip()
    if not any([state, district, city, subdistrict, village]):
        return qs.none()
    if village:
        qs = qs.filter(village__iexact=village)
    if subdistrict:
        qs = qs.filter(subdistrict__iexact=subdistrict)
    if city:
        qs = qs.filter(city__iexact=city)
    if district:
        qs = qs.filter(district__iexact=district)
    if state:
        qs = qs.filter(state__iexact=state)
    return qs


def _location_tags_q(*values):
    query = Q()
    for value in values:
        text = (value or '').strip()
        if text:
            query |= Q(location_tags__icontains=text)
    return query


def apply_video_coverage_scope(qs, location: dict):
    state = (location.get('state') or '').strip()
    district = (location.get('district') or '').strip()
    city = (location.get('city') or '').strip()
    subdistrict = (location.get('subdistrict') or '').strip()
    village = (location.get('village') or '').strip()

    visible_q = (
        Q(coverage_level=NewsVideo.CoverageLevel.GLOBAL)
        | Q(coverage_level__isnull=True)
        | Q(coverage_level='')
    )
    if state:
        visible_q |= Q(coverage_level=NewsVideo.CoverageLevel.STATE) & (
            Q(state__iexact=state) | _location_tags_q(state)
        )
    if district:
        district_q = Q(district__iexact=district) | _location_tags_q(district)
        if state:
            district_q &= Q(state__iexact=state) | Q(state__isnull=True) | Q(state='') | _location_tags_q(state)
        visible_q |= Q(coverage_level=NewsVideo.CoverageLevel.DISTRICT) & district_q

    local_values = [value for value in (village, subdistrict, city) if (value or '').strip()]
    if local_values:
        local_q = Q()
        if village:
            local_q |= Q(village__iexact=village) | _location_tags_q(village)
        if subdistrict:
            local_q |= Q(subdistrict__iexact=subdistrict) | _location_tags_q(subdistrict)
        if city:
            local_q |= Q(city__iexact=city) | _location_tags_q(city)
        if district:
            local_q &= Q(district__iexact=district) | Q(district='') | _location_tags_q(district)
        if state:
            local_q &= Q(state__iexact=state) | Q(state__isnull=True) | Q(state='') | _location_tags_q(state)
        visible_q |= Q(coverage_level=NewsVideo.CoverageLevel.LOCAL) & local_q

    return qs.filter(visible_q)


def video_cache_scope(prefix: str, location: dict) -> str:
    def safe(value: str, default: str = 'all') -> str:
        text = (value or '').strip().lower() or default
        return re.sub(r'[^a-z0-9_.-]+', '-', text).strip('-') or default

    parts = [
        safe(prefix, 'video'),
        safe(location.get('scope') or 'main', 'main'),
        safe(location.get('state') or 'all'),
        safe(location.get('district') or 'all'),
        safe(location.get('city') or 'all'),
        safe(location.get('subdistrict') or 'all'),
        safe(location.get('village') or 'all'),
    ]
    return ':'.join(parts)
