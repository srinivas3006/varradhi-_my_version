from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.core.exceptions import ValidationError

from apps.locations.models import District, State, Subdistrict, Village


@dataclass(frozen=True)
class CanonicalLocation:
    state: State | None = None
    district: District | None = None
    subdistrict: Subdistrict | None = None
    village: Village | None = None

    @property
    def has_value(self) -> bool:
        return any([self.state, self.district, self.subdistrict, self.village])


class LocationReferenceService:
    """Canonical Article location validation and legacy-field synchronization."""

    CANONICAL_FIELDS = (
        'canonical_state',
        'canonical_district',
        'canonical_subdistrict',
        'canonical_village',
    )

    @classmethod
    def sync_article(cls, article) -> None:
        canonical = cls.validate_article(article)
        cls.apply_to_article(article, canonical)

    @classmethod
    def sync_payload(cls, data: dict[str, Any]) -> None:
        canonical = cls.validate_values(
            state=data.get('canonical_state'),
            district=data.get('canonical_district'),
            subdistrict=data.get('canonical_subdistrict'),
            village=data.get('canonical_village'),
        )
        cls.apply_to_payload(data, canonical)

    @classmethod
    def validate_article(cls, article) -> CanonicalLocation:
        return cls.validate_values(
            state=getattr(article, 'canonical_state', None),
            district=getattr(article, 'canonical_district', None),
            subdistrict=getattr(article, 'canonical_subdistrict', None),
            village=getattr(article, 'canonical_village', None),
        )

    @classmethod
    def validate_values(
        cls,
        *,
        state: State | None = None,
        district: District | None = None,
        subdistrict: Subdistrict | None = None,
        village: Village | None = None,
    ) -> CanonicalLocation:
        if village is not None:
            derived_subdistrict = village.subdistrict
            derived_district = derived_subdistrict.district
            derived_state = derived_district.state
            cls._assert_same(subdistrict, derived_subdistrict, 'canonical_village', 'canonical_subdistrict')
            cls._assert_same(district, derived_district, 'canonical_village', 'canonical_district')
            cls._assert_same(state, derived_state, 'canonical_village', 'canonical_state')
            return CanonicalLocation(village=village, subdistrict=derived_subdistrict, district=derived_district, state=derived_state)

        if subdistrict is not None:
            derived_district = subdistrict.district
            derived_state = derived_district.state
            cls._assert_same(district, derived_district, 'canonical_subdistrict', 'canonical_district')
            cls._assert_same(state, derived_state, 'canonical_subdistrict', 'canonical_state')
            return CanonicalLocation(subdistrict=subdistrict, district=derived_district, state=derived_state)

        if district is not None:
            derived_state = district.state
            cls._assert_same(state, derived_state, 'canonical_district', 'canonical_state')
            return CanonicalLocation(district=district, state=derived_state)

        if state is not None:
            return CanonicalLocation(state=state)

        return CanonicalLocation()

    @classmethod
    def apply_to_payload(cls, data: dict[str, Any], canonical: CanonicalLocation) -> None:
        if not canonical.has_value:
            return

        # Store only the most specific canonical FK. Parents are derived from that FK.
        data['canonical_state'] = canonical.state if canonical.state and not any([canonical.district, canonical.subdistrict, canonical.village]) else None
        data['canonical_district'] = canonical.district if canonical.district and not any([canonical.subdistrict, canonical.village]) else None
        data['canonical_subdistrict'] = canonical.subdistrict if canonical.subdistrict and not canonical.village else None
        data['canonical_village'] = canonical.village

        cls.apply_legacy_values(
            data,
            state=canonical.state.name_en if canonical.state else '',
            district=canonical.district.name_en if canonical.district else '',
            subdistrict=canonical.subdistrict.name_en if canonical.subdistrict else '',
            village=canonical.village.name_en if canonical.village else '',
        )

    @classmethod
    def apply_to_article(cls, article, canonical: CanonicalLocation) -> None:
        if not canonical.has_value:
            return
        payload = {
            'metadata': dict(getattr(article, 'metadata', None) or {}),
            'location_tags': list(getattr(article, 'location_tags', None) or []),
        }
        cls.apply_to_payload(payload, canonical)
        for field in cls.CANONICAL_FIELDS:
            setattr(article, field, payload[field])
        article.state = payload.get('state')
        article.district = payload.get('district')
        article.metadata = payload['metadata']
        article.location_tags = payload['location_tags']
        article.is_regional = True

    @staticmethod
    def apply_legacy_values(data: dict[str, Any], *, state: str = '', district: str = '', subdistrict: str = '', village: str = '') -> None:
        metadata = dict(data.get('metadata') or {})
        tags = list(data.get('location_tags') or [])

        if state:
            data['state'] = state
        if district:
            data['district'] = district
        if subdistrict:
            metadata['subdistrict'] = subdistrict
        if village:
            metadata['village'] = village

        for value in (state, district, subdistrict, village):
            value = str(value or '').strip()
            if value and value not in tags:
                tags.append(value)

        data['metadata'] = metadata
        data['location_tags'] = tags
        if any([state, district, subdistrict, village]):
            data['is_regional'] = True

    @staticmethod
    def _assert_same(provided, expected, child_field: str, parent_field: str) -> None:
        if provided is not None and provided.pk != expected.pk:
            raise ValidationError({
                parent_field: f'{parent_field} does not match the hierarchy for {child_field}.'
            })