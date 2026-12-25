from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from apps.locations.models import Village, normalize_location_text


@dataclass(frozen=True)
class GeoNamesCoordinate:
    latitude: Decimal
    longitude: Decimal
    accuracy: int


@dataclass(frozen=True)
class GeoNamesEnrichmentResult:
    source_rows: int
    eligible_rows: int
    database_villages: int
    matched: int
    update_candidates: int
    updated: int
    existing_coordinates: int
    ambiguous: int
    unmatched: int
    invalid_rows: int
    hierarchy_matches: int
    district_fallback_matches: int


class GeoNamesVillageEnrichmentService:
    """Backfill existing village coordinates from the GeoNames postal dump."""

    FIELD_COUNT = 12
    COORDINATE_PLACES = Decimal('0.000001')

    def enrich(
        self,
        file_path: str | Path,
        *,
        apply: bool = False,
        minimum_accuracy: int = 4,
        states: list[str] | None = None,
    ) -> GeoNamesEnrichmentResult:
        path = Path(file_path)
        if not path.is_file():
            raise ValueError(f'GeoNames file does not exist: {path}')
        if not 1 <= minimum_accuracy <= 6:
            raise ValueError('minimum_accuracy must be between 1 and 6.')

        state_filter = {normalize_location_text(value) for value in (states or []) if value.strip()}
        source_index, district_index, source_rows, eligible_rows, invalid_rows = self._load_source(
            path,
            minimum_accuracy=minimum_accuracy,
            state_filter=state_filter,
        )

        villages = list(
            Village.objects.select_related('subdistrict__district__state').only(
                'id',
                'name_en',
                'latitude',
                'longitude',
                'updated_at',
                'subdistrict__name_en',
                'subdistrict__district__name_en',
                'subdistrict__district__state__name_en',
            )
        )
        if state_filter:
            villages = [
                village
                for village in villages
                if normalize_location_text(village.subdistrict.district.state.name_en) in state_filter
            ]

        updates = []
        matched = 0
        existing_coordinates = 0
        ambiguous = 0
        unmatched = 0
        hierarchy_matches = 0
        district_fallback_matches = 0

        database_district_keys = defaultdict(int)
        for village in villages:
            database_district_keys[self._district_village_key(
                village.subdistrict.district.state.name_en,
                village.subdistrict.district.name_en,
                village.name_en,
            )] += 1

        for village in villages:
            key = self._village_key(
                village.subdistrict.district.state.name_en,
                village.subdistrict.district.name_en,
                village.subdistrict.name_en,
                village.name_en,
            )
            coordinates = source_index.get(key)
            match_type = 'hierarchy'
            if not coordinates:
                district_key = self._district_village_key(
                    village.subdistrict.district.state.name_en,
                    village.subdistrict.district.name_en,
                    village.name_en,
                )
                if database_district_keys[district_key] == 1:
                    coordinates = district_index.get(district_key)
                    match_type = 'district_fallback'
            if not coordinates:
                unmatched += 1
                continue

            unique_points = {(item.latitude, item.longitude) for item in coordinates}
            if len(unique_points) != 1:
                ambiguous += 1
                continue

            matched += 1
            if match_type == 'hierarchy':
                hierarchy_matches += 1
            else:
                district_fallback_matches += 1
            if village.latitude is not None or village.longitude is not None:
                existing_coordinates += 1
                continue

            coordinate = max(coordinates, key=lambda item: item.accuracy)
            village.latitude = coordinate.latitude
            village.longitude = coordinate.longitude
            village.updated_at = timezone.now()
            updates.append(village)

        if apply and updates:
            with transaction.atomic():
                Village.objects.bulk_update(
                    updates,
                    ['latitude', 'longitude', 'updated_at'],
                    batch_size=1000,
                )

        return GeoNamesEnrichmentResult(
            source_rows=source_rows,
            eligible_rows=eligible_rows,
            database_villages=len(villages),
            matched=matched,
            update_candidates=len(updates),
            updated=len(updates) if apply else 0,
            existing_coordinates=existing_coordinates,
            ambiguous=ambiguous,
            unmatched=unmatched,
            invalid_rows=invalid_rows,
            hierarchy_matches=hierarchy_matches,
            district_fallback_matches=district_fallback_matches,
        )

    def _load_source(self, path: Path, *, minimum_accuracy: int, state_filter: set[str]):
        index = defaultdict(list)
        district_index = defaultdict(list)
        source_rows = 0
        eligible_rows = 0
        invalid_rows = 0

        with path.open('r', encoding='utf-8', newline='') as handle:
            for row in csv.reader(handle, delimiter='\t'):
                source_rows += 1
                if len(row) < self.FIELD_COUNT:
                    invalid_rows += 1
                    continue

                state, district, subdistrict, place = row[3], row[5], row[7], row[2]
                normalized_state = normalize_location_text(state)
                if state_filter and normalized_state not in state_filter:
                    continue

                try:
                    latitude = Decimal(row[9]).quantize(self.COORDINATE_PLACES)
                    longitude = Decimal(row[10]).quantize(self.COORDINATE_PLACES)
                    accuracy = int(row[11])
                except (InvalidOperation, TypeError, ValueError):
                    invalid_rows += 1
                    continue

                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    invalid_rows += 1
                    continue
                if accuracy < minimum_accuracy:
                    continue
                if not all((state, district, subdistrict, place)):
                    continue

                eligible_rows += 1
                key = self._village_key(state, district, subdistrict, place)
                coordinate = GeoNamesCoordinate(latitude, longitude, accuracy)
                index[key].append(coordinate)
                district_index[self._district_village_key(state, district, place)].append(coordinate)

        return index, district_index, source_rows, eligible_rows, invalid_rows

    @staticmethod
    def _village_key(state: str, district: str, subdistrict: str, village: str) -> tuple[str, str, str, str]:
        return tuple(normalize_location_text(value) for value in (state, district, subdistrict, village))

    @staticmethod
    def _district_village_key(state: str, district: str, village: str) -> tuple[str, str, str]:
        return tuple(normalize_location_text(value) for value in (state, district, village))
