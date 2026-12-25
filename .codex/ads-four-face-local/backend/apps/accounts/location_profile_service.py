from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.locations.models import District, State, Subdistrict, Village
from apps.locations.services.location_reference_service import LocationReferenceService


@dataclass(frozen=True)
class UserLocationPayload:
    state: State | None = None
    district: District | None = None
    subdistrict: Subdistrict | None = None
    village: Village | None = None

    @property
    def most_specific_type(self) -> str:
        if self.village:
            return 'village'
        if self.subdistrict:
            return 'subdistrict'
        if self.district:
            return 'district'
        if self.state:
            return 'state'
        return ''

    @property
    def most_specific_id(self):
        obj = self.village or self.subdistrict or self.district or self.state
        return getattr(obj, 'id', None)

    def as_text(self) -> dict[str, str]:
        return {
            'state': self.state.name_en if self.state else '',
            'district': self.district.name_en if self.district else '',
            'subdistrict': self.subdistrict.name_en if self.subdistrict else '',
            'village': self.village.name_en if self.village else '',
        }


def canonical_payload_from_ids(data: dict[str, Any]) -> UserLocationPayload:
    state = _get_optional(State, data.get('canonical_state') or data.get('state_id'))
    district = _get_optional(District, data.get('canonical_district') or data.get('district_id'))
    subdistrict = _get_optional(Subdistrict, data.get('canonical_subdistrict') or data.get('subdistrict_id'))
    village = _get_optional(Village, data.get('canonical_village') or data.get('village_id'))
    canonical = LocationReferenceService.validate_values(
        state=state,
        district=district,
        subdistrict=subdistrict,
        village=village,
    )
    for field in ('state', 'district', 'subdistrict', 'village'):
        location = getattr(canonical, field)
        if location is not None and not location.is_active:
            raise ValidationError({field: 'Location not found or inactive.'})
    return UserLocationPayload(
        state=canonical.state,
        district=canonical.district,
        subdistrict=canonical.subdistrict,
        village=canonical.village,
    )


def apply_home_location(user, payload: UserLocationPayload, *, source: str = 'canonical_profile') -> None:
    user.canonical_state = payload.state if payload.most_specific_type == 'state' else None
    user.canonical_district = payload.district if payload.most_specific_type == 'district' else None
    user.canonical_subdistrict = payload.subdistrict if payload.most_specific_type == 'subdistrict' else None
    user.canonical_village = payload.village
    texts = payload.as_text()
    user.location_state = texts['state'] or None
    user.location_district = texts['district'] or None
    user.location_subdistrict = texts['subdistrict'] or None
    user.location_village = texts['village'] or None
    user.location_city = None
    user.location_source = source
    user.location_updated_at = timezone.now()
    user.save(update_fields=[
        'canonical_state',
        'canonical_district',
        'canonical_subdistrict',
        'canonical_village',
        'location_state',
        'location_district',
        'location_subdistrict',
        'location_village',
        'location_city',
        'location_source',
        'location_updated_at',
        'updated_at',
    ])


def location_text_updates(previous: dict, data: dict) -> dict:
    """Keep partial text updates safe without treating token refreshes as moves."""
    hierarchy = ('state', 'district', 'subdistrict', 'village')
    updates = {
        'location_' + field: (value.strip() or None) if isinstance(value, str) else value
        for field, value in data.items()
        if field in (*hierarchy, 'city', 'country')
    }
    changed = [
        field for field in hierarchy
        if 'location_' + field in updates
        and str(updates['location_' + field] or '').casefold()
        != str(previous.get('location_' + field) or '').strip().casefold()
    ]
    if changed:
        first = min(hierarchy.index(field) for field in changed)
        for field in (*hierarchy[first + 1:], 'city'):
            updates.setdefault('location_' + field, None)
        updates.update({'canonical_' + field: None for field in hierarchy})
    return updates


def user_location_text(user) -> dict[str, str]:
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    payload = payload_from_user(user)
    if payload.most_specific_type:
        return payload.as_text()
    return {
        'village': (getattr(user, 'location_village', '') or '').strip(),
        'subdistrict': (getattr(user, 'location_subdistrict', '') or '').strip(),
        'district': (getattr(user, 'location_district', '') or getattr(user, 'location_city', '') or '').strip(),
        'state': (getattr(user, 'location_state', '') or '').strip(),
    }


def payload_from_user(user) -> UserLocationPayload:
    village = getattr(user, 'canonical_village', None)
    subdistrict = getattr(user, 'canonical_subdistrict', None)
    district = getattr(user, 'canonical_district', None)
    state = getattr(user, 'canonical_state', None)
    canonical = LocationReferenceService.validate_values(
        state=state,
        district=district,
        subdistrict=subdistrict,
        village=village,
    )
    return UserLocationPayload(canonical.state, canonical.district, canonical.subdistrict, canonical.village)


def location_identity(payload: UserLocationPayload) -> tuple[str, str]:
    return payload.most_specific_type, str(payload.most_specific_id or '')


def _get_optional(model, value):
    if not value:
        return None
    queryset = model.objects.filter(is_active=True)
    if model is Village:
        queryset = queryset.select_related('subdistrict', 'subdistrict__district', 'subdistrict__district__state')
    elif model is Subdistrict:
        queryset = queryset.select_related('district', 'district__state')
    elif model is District:
        queryset = queryset.select_related('state')
    try:
        return queryset.get(id=value)
    except model.DoesNotExist as exc:
        raise ValidationError({model.__name__.lower(): 'Location not found or inactive.'}) from exc
