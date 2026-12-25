from __future__ import annotations

import re
import string
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable

from apps.locations.models import District, LocationAlias, State, Subdistrict, Village, normalize_location_text


class MatchType:
    EXACT_LGD_CODE = 'EXACT_LGD_CODE'
    EXACT_ALIAS = 'EXACT_ALIAS'
    EXACT_NAME = 'EXACT_NAME'
    NORMALIZED_NAME = 'NORMALIZED_NAME'
    AMBIGUOUS = 'AMBIGUOUS'
    NOT_FOUND = 'NOT_FOUND'
    EMPTY = 'EMPTY'


@dataclass(frozen=True)
class LocationResolution:
    confidence: float
    match_type: str
    matched_location: object | None = None
    reason: str = ''
    state: State | None = None
    district: District | None = None
    subdistrict: Subdistrict | None = None
    village: Village | None = None

    @property
    def resolved(self) -> bool:
        return self.matched_location is not None and self.match_type not in {MatchType.AMBIGUOUS, MatchType.NOT_FOUND, MatchType.EMPTY}

    @property
    def level(self) -> str:
        if self.village is not None:
            return 'village'
        if self.subdistrict is not None:
            return 'subdistrict'
        if self.district is not None:
            return 'district'
        if self.state is not None:
            return 'state'
        return ''

    def canonical_payload(self) -> dict:
        if self.village is not None:
            return {'canonical_village': self.village}
        if self.subdistrict is not None:
            return {'canonical_subdistrict': self.subdistrict}
        if self.district is not None:
            return {'canonical_district': self.district}
        if self.state is not None:
            return {'canonical_state': self.state}
        return {}

    def as_report_row(self, article_id=None, legacy: dict | None = None) -> dict:
        matched = self.matched_location
        return {
            'article_id': str(article_id or ''),
            'resolved': self.resolved,
            'level': self.level,
            'confidence': self.confidence,
            'match_type': self.match_type,
            'matched_id': str(getattr(matched, 'id', '') or ''),
            'matched_name': getattr(matched, 'name_en', '') or '',
            'reason': self.reason,
            'state': (legacy or {}).get('state', ''),
            'district': (legacy or {}).get('district', ''),
            'subdistrict': (legacy or {}).get('subdistrict', ''),
            'village': (legacy or {}).get('village', ''),
            'city': (legacy or {}).get('city', ''),
        }


class LocationResolverService:
    """Resolve legacy article location text to canonical Location Master rows."""

    def __init__(self):
        self.states = list(State.objects.filter(is_active=True))
        self.districts = list(District.objects.filter(is_active=True, state__is_active=True).select_related('state'))
        self.subdistricts = list(Subdistrict.objects.filter(is_active=True, district__is_active=True, district__state__is_active=True).select_related('district', 'district__state'))
        self.villages = list(Village.objects.filter(is_active=True, subdistrict__is_active=True, subdistrict__district__is_active=True, subdistrict__district__state__is_active=True).select_related('subdistrict', 'subdistrict__district', 'subdistrict__district__state'))
        self.aliases = list(LocationAlias.objects.filter(is_active=True).select_related('state', 'district', 'subdistrict', 'village'))
        self._build_indexes()

    @staticmethod
    def normalize(value) -> str:
        text = unicodedata.normalize('NFKC', str(value or '')).strip().casefold()
        text = text.replace('-', ' ')
        text = text.translate(str.maketrans('', '', string.punctuation))
        text = re.sub(r'\s+', ' ', text).strip()
        return normalize_location_text(text)

    def resolve_article(self, article) -> LocationResolution:
        metadata = getattr(article, 'metadata', None) or {}
        legacy = {
            'state': getattr(article, 'state', '') or '',
            'district': getattr(article, 'district', '') or '',
            'subdistrict': metadata.get('subdistrict') or '',
            'village': metadata.get('village') or '',
            'city': metadata.get('city') or '',
            'location_tags': getattr(article, 'location_tags', None) or [],
        }
        return self.resolve_legacy(legacy)

    def resolve_legacy(self, legacy: dict) -> LocationResolution:
        state_text = self._first_non_empty(legacy.get('state'), self._tag_at(legacy, 'state'))
        district_text = self._first_non_empty(legacy.get('district'), legacy.get('city'), self._tag_at(legacy, 'district'))
        subdistrict_text = self._first_non_empty(legacy.get('subdistrict'), self._tag_at(legacy, 'subdistrict'))
        village_text = self._first_non_empty(legacy.get('village'), self._tag_at(legacy, 'village'))

        state = self._resolve_one('state', state_text)
        if state.match_type == MatchType.AMBIGUOUS:
            return state
        district = self._resolve_one('district', district_text, state=state.state)
        if district.match_type == MatchType.AMBIGUOUS:
            return district
        subdistrict = self._resolve_one('subdistrict', subdistrict_text, state=state.state, district=district.district)
        if subdistrict.match_type == MatchType.AMBIGUOUS:
            return subdistrict
        village = self._resolve_one('village', village_text, state=state.state, district=district.district, subdistrict=subdistrict.subdistrict)
        if village.match_type == MatchType.AMBIGUOUS:
            return village

        if village.resolved:
            return village
        if subdistrict.resolved:
            return subdistrict
        if district.resolved:
            return district
        if state.resolved:
            return state
        return LocationResolution(confidence=0.0, match_type=MatchType.NOT_FOUND, reason='No legacy location text resolved.')

    def _resolve_one(self, level: str, value: str, *, state: State | None = None, district: District | None = None, subdistrict: Subdistrict | None = None) -> LocationResolution:
        raw = str(value or '').strip()
        if not raw:
            return LocationResolution(confidence=0.0, match_type=MatchType.EMPTY, reason=f'No {level} value supplied.')
        normalized = self.normalize(raw)
        candidates = self._candidate_records(level, state=state, district=district, subdistrict=subdistrict)

        for match_type, index in self._ordered_indexes(level):
            key = normalized if match_type in {MatchType.EXACT_ALIAS, MatchType.NORMALIZED_NAME} else raw.casefold()
            matches = [obj for obj in index.get(key, []) if obj in candidates]
            result = self._result_from_matches(level, raw, matches, match_type)
            if result.match_type != MatchType.NOT_FOUND:
                return result
        return LocationResolution(confidence=0.0, match_type=MatchType.NOT_FOUND, reason=f'{level} "{raw}" was not found.')

    def _result_from_matches(self, level: str, raw: str, matches: list, match_type: str) -> LocationResolution:
        unique = list({obj.pk: obj for obj in matches}.values())
        if not unique:
            return LocationResolution(confidence=0.0, match_type=MatchType.NOT_FOUND, reason='No candidates matched.')
        if len(unique) > 1:
            return LocationResolution(confidence=0.0, match_type=MatchType.AMBIGUOUS, reason=f'{level} "{raw}" matched {len(unique)} records.')
        obj = unique[0]
        confidence = {
            MatchType.EXACT_LGD_CODE: 1.0,
            MatchType.EXACT_ALIAS: 0.98,
            MatchType.EXACT_NAME: 0.96,
            MatchType.NORMALIZED_NAME: 0.9,
        }.get(match_type, 0.0)
        return self._resolution_for_object(level, obj, confidence, match_type, f'{level} "{raw}" resolved by {match_type}.')

    def _resolution_for_object(self, level: str, obj, confidence: float, match_type: str, reason: str) -> LocationResolution:
        if level == 'state':
            return LocationResolution(confidence, match_type, obj, reason, state=obj)
        if level == 'district':
            return LocationResolution(confidence, match_type, obj, reason, state=obj.state, district=obj)
        if level == 'subdistrict':
            return LocationResolution(confidence, match_type, obj, reason, state=obj.district.state, district=obj.district, subdistrict=obj)
        return LocationResolution(confidence, match_type, obj, reason, state=obj.subdistrict.district.state, district=obj.subdistrict.district, subdistrict=obj.subdistrict, village=obj)

    def _build_indexes(self) -> None:
        self.indexes = defaultdict(lambda: defaultdict(list))
        for level, objects, code_field in (
            ('state', self.states, 'lgd_state_code'),
            ('district', self.districts, 'lgd_district_code'),
            ('subdistrict', self.subdistricts, 'lgd_subdistrict_code'),
            ('village', self.villages, 'lgd_village_code'),
        ):
            for obj in objects:
                self._add(level, MatchType.EXACT_NAME, obj.name_en, obj, exact=True)
                self._add(level, MatchType.EXACT_NAME, obj.name_te, obj, exact=True)
                self._add(level, MatchType.NORMALIZED_NAME, obj.name_en, obj)
                self._add(level, MatchType.NORMALIZED_NAME, obj.name_te, obj)
                self._add(level, MatchType.EXACT_LGD_CODE, getattr(obj, code_field, ''), obj, exact=True)
                self._add(level, MatchType.EXACT_LGD_CODE, getattr(obj, 'code', ''), obj, exact=True)
        for alias in self.aliases:
            level, obj = self._alias_target(alias)
            if level and obj:
                self._add(level, MatchType.EXACT_ALIAS, alias.alias, obj)
                self._add(level, MatchType.EXACT_ALIAS, alias.normalized_alias, obj)

    def _add(self, level: str, match_type: str, value, obj, *, exact: bool = False) -> None:
        if value in (None, ''):
            return
        key = str(value).strip().casefold() if exact else self.normalize(value)
        if key:
            self.indexes[(level, match_type)][key].append(obj)

    def _ordered_indexes(self, level: str):
        return [
            (MatchType.EXACT_LGD_CODE, self.indexes[(level, MatchType.EXACT_LGD_CODE)]),
            (MatchType.EXACT_ALIAS, self.indexes[(level, MatchType.EXACT_ALIAS)]),
            (MatchType.EXACT_NAME, self.indexes[(level, MatchType.EXACT_NAME)]),
            (MatchType.NORMALIZED_NAME, self.indexes[(level, MatchType.NORMALIZED_NAME)]),
        ]

    def _candidate_records(self, level: str, *, state=None, district=None, subdistrict=None) -> set:
        if level == 'state':
            return set(self.states)
        if level == 'district':
            return {obj for obj in self.districts if state is None or obj.state_id == state.id}
        if level == 'subdistrict':
            return {
                obj for obj in self.subdistricts
                if (district is None or obj.district_id == district.id)
                and (state is None or obj.district.state_id == state.id)
            }
        return {
            obj for obj in self.villages
            if (subdistrict is None or obj.subdistrict_id == subdistrict.id)
            and (district is None or obj.subdistrict.district_id == district.id)
            and (state is None or obj.subdistrict.district.state_id == state.id)
        }

    @staticmethod
    def _alias_target(alias: LocationAlias):
        if alias.state_id:
            return 'state', alias.state
        if alias.district_id:
            return 'district', alias.district
        if alias.subdistrict_id:
            return 'subdistrict', alias.subdistrict
        if alias.village_id:
            return 'village', alias.village
        return '', None

    @staticmethod
    def _first_non_empty(*values) -> str:
        for value in values:
            value = str(value or '').strip()
            if value:
                return value
        return ''

    @staticmethod
    def _tag_at(legacy: dict, level: str) -> str:
        tags = [str(tag or '').strip() for tag in (legacy.get('location_tags') or []) if str(tag or '').strip()]
        if not tags:
            return ''
        # Conservative fallback only: use common ordering [state, district, subdistrict, village]
        positions = {'state': 0, 'district': 1, 'subdistrict': 2, 'village': 3}
        pos = positions.get(level)
        return tags[pos] if pos is not None and len(tags) > pos else ''

    @staticmethod
    def summarize(results: Iterable[LocationResolution]) -> dict:
        counter = Counter(result.match_type for result in results)
        levels = Counter(result.level or 'none' for result in results)
        return {'match_types': dict(counter), 'levels': dict(levels)}