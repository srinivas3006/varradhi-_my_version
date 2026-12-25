from __future__ import annotations

import csv
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from apps.locations.models import District, LocationAlias, LocationImportBatch, State, Subdistrict, Village, normalize_location_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LocationImportResult:
    batch: LocationImportBatch
    created: dict[str, int]


@dataclass
class LocationValidationReport:
    total_rows: int = 0
    duplicate_rows: int = 0
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {
            'total_rows': self.total_rows,
            'duplicate_rows': self.duplicate_rows,
            'error_count': len(self.errors),
            'warning_count': len(self.warnings),
            'errors': self.errors[:500],
            'warnings': self.warnings[:500],
        }


class LocationImportService:
    REQUIRED_COLUMNS = {'state_name_en', 'district_name_en', 'subdistrict_name_en', 'village_name_en'}
    BULK_BATCH_SIZE = 1000
    PROGRESS_INTERVAL = 1000

    def import_csv(self, file_path: str, *, source_name: str = 'csv', dry_run: bool = False, created_by=None) -> LocationImportResult:
        started = time.perf_counter()
        path = Path(file_path)
        created = {'states': 0, 'districts': 0, 'subdistricts': 0, 'villages': 0, 'aliases': 0}
        updated = {'states': 0, 'districts': 0, 'subdistricts': 0, 'villages': 0}
        validation = self.validate_csv(path)

        if dry_run:
            batch = self._build_unsaved_batch(path, source_name, LocationImportBatch.Status.DRY_RUN, validation, created, updated, started)
            logger.info('location import dry-run: source=%s total=%s errors=%s duplicates=%s elapsed_ms=%s', source_name, validation.total_rows, len(validation.errors), validation.duplicate_rows, batch.metadata['elapsed_ms'])
            return LocationImportResult(batch=batch, created=created)

        if not validation.is_valid:
            batch = LocationImportBatch.objects.create(
                source_name=source_name,
                source_file_name=path.name,
                total_rows=validation.total_rows,
                imported_rows=0,
                failed_rows=len(validation.errors),
                status=LocationImportBatch.Status.FAILED,
                error_summary=f'{len(validation.errors)} validation error(s). Import stopped.',
                failed_row_details=validation.errors[:500],
                metadata={'validation': validation.as_dict(), 'created': created, 'updated': updated, 'elapsed_ms': self._elapsed_ms(started)},
                created_by=created_by if getattr(created_by, 'is_authenticated', True) else None,
                completed_at=timezone.now(),
            )
            logger.error('location import validation failed: source=%s total=%s errors=%s', source_name, validation.total_rows, len(validation.errors))
            return LocationImportResult(batch=batch, created=created)

        batch = LocationImportBatch.objects.create(
            source_name=source_name,
            source_file_name=path.name,
            status=LocationImportBatch.Status.PENDING,
            created_by=created_by if getattr(created_by, 'is_authenticated', True) else None,
            metadata={'validation': validation.as_dict(), 'rollback_ready': True, 'batch_size': self.BULK_BATCH_SIZE},
        )

        try:
            rows = self._collect_unique_rows(path, validation.total_rows)
            specs = self._collect_specs(rows)
            caches = self._load_existing_caches()
            created, updated = self._bulk_import_specs(specs, caches)
            imported_rows = len(rows)
            elapsed_ms = self._elapsed_ms(started)
            rows_per_second = round(imported_rows / max(elapsed_ms / 1000, 0.001), 2)

            batch.total_rows = validation.total_rows
            batch.imported_rows = imported_rows
            batch.failed_rows = 0
            batch.status = LocationImportBatch.Status.COMPLETED
            batch.error_summary = ''
            batch.failed_row_details = []
            batch.metadata = {
                **(batch.metadata or {}),
                'created': created,
                'updated': updated,
                'duplicates_skipped': validation.duplicate_rows,
                'validation_warnings': len(validation.warnings),
                'elapsed_ms': elapsed_ms,
                'rows_per_second': rows_per_second,
                'estimated_sql_queries': self._estimated_query_count(created, updated),
                'mode': 'bulk',
            }
            batch.completed_at = timezone.now()
            batch.save(update_fields=['total_rows', 'imported_rows', 'failed_rows', 'status', 'error_summary', 'failed_row_details', 'metadata', 'completed_at', 'updated_at'])
            logger.info(
                'location bulk import completed: source=%s total=%s imported=%s duplicates=%s created=%s updated=%s elapsed_ms=%s rows_per_second=%s',
                source_name,
                batch.total_rows,
                batch.imported_rows,
                validation.duplicate_rows,
                created,
                updated,
                elapsed_ms,
                rows_per_second,
            )
        except Exception as exc:
            batch.status = LocationImportBatch.Status.FAILED
            batch.error_summary = str(exc)
            batch.failed_rows = validation.total_rows
            batch.failed_row_details = [{'row': None, 'error': str(exc), 'data': {}}]
            batch.metadata = {**(batch.metadata or {}), 'created': created, 'updated': updated, 'elapsed_ms': self._elapsed_ms(started), 'mode': 'bulk'}
            batch.completed_at = timezone.now()
            batch.save(update_fields=['failed_rows', 'status', 'error_summary', 'failed_row_details', 'metadata', 'completed_at', 'updated_at'])
            logger.exception('location bulk import failed: source=%s', source_name)
        return LocationImportResult(batch=batch, created=created)

    def validate_csv(self, file_path: str | Path) -> LocationValidationReport:
        path = Path(file_path)
        report = LocationValidationReport()
        seen_codes = {'state': {}, 'district': {}, 'subdistrict': {}, 'village': {}}
        seen_village_keys = set()
        headers = self._read_headers(path)
        self._validate_columns(headers)
        requires_lgd_codes = any(header.startswith('lgd_') or header.endswith('_lgd_code') for header in headers)

        for line_number, row in enumerate(self._iter_rows(path), start=2):
            report.total_rows += 1
            row_errors = self._validate_required_values(row)
            state_code = self._lgd_code(row, 'state')
            district_code = self._lgd_code(row, 'district')
            subdistrict_code = self._lgd_code(row, 'subdistrict')
            village_code = self._lgd_code(row, 'village')

            if requires_lgd_codes:
                if not state_code:
                    row_errors.append('state_lgd_code is required for LGD imports')
                if not district_code:
                    row_errors.append('district_lgd_code is required for LGD imports')
                if not subdistrict_code:
                    row_errors.append('subdistrict_lgd_code is required for LGD imports')
                if not village_code:
                    row_errors.append('village_lgd_code is required for LGD imports')

            hierarchy_key = (state_code, district_code, subdistrict_code, self._slug(row.get('village_slug'), row.get('village_name_en')))
            exact_village_key = self._row_identity(row)
            if exact_village_key in seen_village_keys:
                report.duplicate_rows += 1
                continue
            seen_village_keys.add(exact_village_key)

            row_errors.extend(self._track_code(seen_codes['state'], state_code, row.get('state_name_en'), 'state_lgd_code'))
            row_warnings = []
            row_warnings.extend(self._track_code(seen_codes['district'], district_code, (state_code, row.get('district_name_en')), 'district_lgd_code'))
            row_warnings.extend(self._track_code(seen_codes['subdistrict'], subdistrict_code, (district_code, row.get('subdistrict_name_en')), 'subdistrict_lgd_code'))
            row_warnings.extend(self._track_code(seen_codes['village'], village_code, hierarchy_key, 'village_lgd_code'))
            if row_warnings:
                report.warnings.append({'row': line_number, 'warnings': row_warnings, 'data': row})

            if row_errors:
                report.errors.append({'row': line_number, 'errors': row_errors, 'data': row})
        return report

    def _collect_unique_rows(self, path: Path, total_rows: int) -> list[dict]:
        rows = []
        seen = set()
        started = time.perf_counter()
        for index, row in enumerate(self._iter_rows(path), start=1):
            identity = self._row_identity(row)
            if identity in seen:
                continue
            seen.add(identity)
            rows.append(row)
            if index % self.PROGRESS_INTERVAL == 0:
                self._log_progress(index, total_rows, started)
        if total_rows:
            self._log_progress(total_rows, total_rows, started)
        return rows

    def _collect_specs(self, rows: list[dict]) -> dict:
        specs = {'states': {}, 'districts': {}, 'subdistricts': {}, 'villages': {}, 'aliases': []}
        for row in rows:
            state_slug = self._slug(row.get('state_slug'), row.get('state_name_en'))
            state_key = state_slug
            specs['states'].setdefault(state_key, {
                'slug': state_slug,
                'name_en': self._required(row, 'state_name_en'),
                'name_te': row.get('state_name_te', '').strip(),
                'code': row.get('state_code', '').strip() or self._lgd_code(row, 'state') or None,
                'lgd_state_code': self._lgd_code(row, 'state') or None,
                'sort_order': self._int(row.get('state_sort_order')),
            })

            district_slug = self._unique_child_slug(specs['districts'], state_key, self._slug(row.get('district_slug'), row.get('district_name_en')), self._lgd_code(row, 'district'))
            district_key = (state_key, district_slug)
            specs['districts'].setdefault(district_key, {
                'state_key': state_key,
                'slug': district_slug,
                'name_en': self._required(row, 'district_name_en'),
                'name_te': row.get('district_name_te', '').strip(),
                'code': self._legacy_code(row, 'district'),
                'lgd_district_code': self._lgd_code(row, 'district') or None,
                'sort_order': self._int(row.get('district_sort_order')),
            })

            subdistrict_slug = self._unique_child_slug(specs['subdistricts'], district_key, self._slug(row.get('subdistrict_slug'), row.get('subdistrict_name_en')), self._lgd_code(row, 'subdistrict'))
            subdistrict_key = (district_key, subdistrict_slug)
            specs['subdistricts'].setdefault(subdistrict_key, {
                'district_key': district_key,
                'slug': subdistrict_slug,
                'name_en': self._required(row, 'subdistrict_name_en'),
                'name_te': row.get('subdistrict_name_te', '').strip(),
                'code': self._legacy_code(row, 'subdistrict'),
                'lgd_subdistrict_code': self._lgd_code(row, 'subdistrict') or None,
                'sort_order': self._int(row.get('subdistrict_sort_order')),
            })

            village_slug = self._unique_child_slug(specs['villages'], subdistrict_key, self._slug(row.get('village_slug'), row.get('village_name_en')), self._lgd_code(row, 'village'))
            village_key = (subdistrict_key, village_slug)
            specs['villages'].setdefault(village_key, {
                'subdistrict_key': subdistrict_key,
                'slug': village_slug,
                'name_en': self._required(row, 'village_name_en'),
                'name_te': row.get('village_name_te', '').strip(),
                'pincode': row.get('pincode', '').strip(),
                'lgd_village_code': self._lgd_code(row, 'village') or None,
                'latitude': row.get('latitude') or None,
                'longitude': row.get('longitude') or None,
                'sort_order': self._int(row.get('village_sort_order')),
            })

            specs['aliases'].extend(self._alias_specs(row, state_key, district_key, subdistrict_key, village_key))
        return specs

    @staticmethod
    def _unique_child_slug(existing_specs: dict, parent_key, base_slug: str, lgd_code: str) -> str:
        candidate = base_slug
        existing_key = (parent_key, candidate)
        if existing_key not in existing_specs:
            return candidate
        existing = existing_specs[existing_key]
        existing_lgd = existing.get('lgd_district_code') or existing.get('lgd_subdistrict_code') or existing.get('lgd_village_code')
        if not lgd_code or existing_lgd == lgd_code:
            return candidate
        candidate = f'{base_slug}-{lgd_code}'
        counter = 2
        while (parent_key, candidate) in existing_specs:
            candidate = f'{base_slug}-{lgd_code}-{counter}'
            counter += 1
        return candidate

    def _bulk_import_specs(self, specs: dict, caches: dict) -> tuple[dict[str, int], dict[str, int]]:
        created = {'states': 0, 'districts': 0, 'subdistricts': 0, 'villages': 0, 'aliases': 0}
        updated = {'states': 0, 'districts': 0, 'subdistricts': 0, 'villages': 0}

        created['states'], updated['states'] = self._bulk_create_states(specs['states'], caches)
        caches = self._load_existing_caches()
        created['districts'], updated['districts'] = self._bulk_create_districts(specs['districts'], caches)
        caches = self._load_existing_caches()
        created['subdistricts'], updated['subdistricts'] = self._bulk_create_subdistricts(specs['subdistricts'], caches)
        caches = self._load_existing_caches()
        created['villages'], updated['villages'] = self._bulk_create_villages(specs['villages'], caches)
        caches = self._load_existing_caches()
        created['aliases'] = self._bulk_create_aliases(specs['aliases'], caches)
        return created, updated

    def _bulk_create_states(self, specs: dict, caches: dict) -> tuple[int, int]:
        objects = []
        updates = []
        for spec in specs.values():
            obj = self._state_from_cache(spec, caches)
            if obj:
                changed = self._apply_missing_fields(obj, spec, ['lgd_state_code', 'name_te'])
                if changed:
                    updates.append(obj)
                continue
            objects.append(State(**spec))
        with transaction.atomic():
            if objects:
                State.objects.bulk_create(objects, batch_size=self.BULK_BATCH_SIZE, ignore_conflicts=True)
            if updates:
                State.objects.bulk_update(updates, ['lgd_state_code', 'name_te', 'updated_at'], batch_size=self.BULK_BATCH_SIZE)
        self._log_batch('states', len(objects), len(updates))
        return len(objects), len(updates)

    def _bulk_create_districts(self, specs: dict, caches: dict) -> tuple[int, int]:
        objects = []
        updates = []
        for spec in specs.values():
            state = caches['states_by_slug'][spec['state_key']]
            obj = caches['districts_by_slug'].get((str(state.id), spec['slug']))
            if obj:
                changed = self._apply_missing_fields(obj, spec, ['lgd_district_code', 'name_te'])
                if changed:
                    updates.append(obj)
                continue
            objects.append(District(state=state, slug=spec['slug'], name_en=spec['name_en'], name_te=spec['name_te'], code=spec['code'], lgd_district_code=spec['lgd_district_code'], sort_order=spec['sort_order']))
        with transaction.atomic():
            if objects:
                District.objects.bulk_create(objects, batch_size=self.BULK_BATCH_SIZE, ignore_conflicts=True)
            if updates:
                District.objects.bulk_update(updates, ['lgd_district_code', 'name_te', 'updated_at'], batch_size=self.BULK_BATCH_SIZE)
        self._log_batch('districts', len(objects), len(updates))
        return len(objects), len(updates)

    def _bulk_create_subdistricts(self, specs: dict, caches: dict) -> tuple[int, int]:
        objects = []
        updates = []
        for spec in specs.values():
            district = self._district_from_key(spec['district_key'], caches)
            obj = caches['subdistricts_by_slug'].get((str(district.id), spec['slug']))
            if obj:
                changed = self._apply_missing_fields(obj, spec, ['lgd_subdistrict_code', 'name_te'])
                if changed:
                    updates.append(obj)
                continue
            objects.append(Subdistrict(district=district, slug=spec['slug'], name_en=spec['name_en'], name_te=spec['name_te'], code=spec['code'], lgd_subdistrict_code=spec['lgd_subdistrict_code'], sort_order=spec['sort_order']))
        with transaction.atomic():
            if objects:
                Subdistrict.objects.bulk_create(objects, batch_size=self.BULK_BATCH_SIZE, ignore_conflicts=True)
            if updates:
                Subdistrict.objects.bulk_update(updates, ['lgd_subdistrict_code', 'name_te', 'updated_at'], batch_size=self.BULK_BATCH_SIZE)
        self._log_batch('subdistricts', len(objects), len(updates))
        return len(objects), len(updates)

    def _bulk_create_villages(self, specs: dict, caches: dict) -> tuple[int, int]:
        objects = []
        updates = []
        for spec in specs.values():
            subdistrict = self._subdistrict_from_key(spec['subdistrict_key'], caches)
            obj = caches['villages_by_slug'].get((str(subdistrict.id), spec['slug']))
            if obj:
                changed = self._apply_missing_fields(
                    obj,
                    spec,
                    ['lgd_village_code', 'name_te', 'pincode', 'latitude', 'longitude'],
                )
                if changed:
                    updates.append(obj)
                continue
            objects.append(Village(subdistrict=subdistrict, slug=spec['slug'], name_en=spec['name_en'], name_te=spec['name_te'], pincode=spec['pincode'], lgd_village_code=spec['lgd_village_code'], latitude=spec['latitude'], longitude=spec['longitude'], sort_order=spec['sort_order']))
        with transaction.atomic():
            for start in range(0, len(objects), self.BULK_BATCH_SIZE):
                batch_started = time.perf_counter()
                batch = objects[start:start + self.BULK_BATCH_SIZE]
                Village.objects.bulk_create(batch, batch_size=self.BULK_BATCH_SIZE, ignore_conflicts=True)
                logger.info('location import batch villages: batch=%s rows=%s inserted=%s skipped=0 time_seconds=%s', start // self.BULK_BATCH_SIZE + 1, len(batch), len(batch), round(time.perf_counter() - batch_started, 2))
            if updates:
                Village.objects.bulk_update(
                    updates,
                    ['lgd_village_code', 'name_te', 'pincode', 'latitude', 'longitude', 'updated_at'],
                    batch_size=self.BULK_BATCH_SIZE,
                )
        self._log_batch('villages', len(objects), len(updates))
        return len(objects), len(updates)

    def _bulk_create_aliases(self, alias_specs: list[dict], caches: dict) -> int:
        existing = set(LocationAlias.objects.values_list('normalized_alias', 'language', 'state_id', 'district_id', 'subdistrict_id', 'village_id'))
        seen = set()
        objects = []
        for spec in alias_specs:
            target = self._alias_target(spec, caches)
            key = (normalize_location_text(spec['alias']), spec['language'], target.get('state_id'), target.get('district_id'), target.get('subdistrict_id'), target.get('village_id'))
            if key in existing or key in seen:
                continue
            seen.add(key)
            objects.append(LocationAlias(alias=spec['alias'], normalized_alias=key[0], language=spec['language'], **target))
        with transaction.atomic():
            if objects:
                LocationAlias.objects.bulk_create(objects, batch_size=self.BULK_BATCH_SIZE, ignore_conflicts=True)
        self._log_batch('aliases', len(objects), 0)
        return len(objects)

    def _validate_columns(self, columns: list[str]) -> None:
        missing = self.REQUIRED_COLUMNS - set(columns)
        if missing:
            raise ValueError(f'Missing required column(s): {", ".join(sorted(missing))}')

    def _validate_required_values(self, row: dict) -> list[str]:
        errors = []
        for key in sorted(self.REQUIRED_COLUMNS):
            if not (row.get(key) or '').strip():
                errors.append(f'{key} is required')
        return errors

    def _load_existing_caches(self) -> dict:
        states = list(State.objects.all())
        districts = list(District.objects.select_related('state').all())
        subdistricts = list(Subdistrict.objects.select_related('district', 'district__state').all())
        villages = list(Village.objects.select_related('subdistrict', 'subdistrict__district').all())
        return {
            'states_by_lgd': {obj.lgd_state_code: obj for obj in states if obj.lgd_state_code},
            'states_by_slug': {obj.slug: obj for obj in states},
            'districts_by_slug': {(str(obj.state_id), obj.slug): obj for obj in districts},
            'subdistricts_by_slug': {(str(obj.district_id), obj.slug): obj for obj in subdistricts},
            'villages_by_slug': {(str(obj.subdistrict_id), obj.slug): obj for obj in villages},
        }

    def _state_from_cache(self, spec: dict, caches: dict):
        if spec.get('lgd_state_code') and spec['lgd_state_code'] in caches['states_by_lgd']:
            return caches['states_by_lgd'][spec['lgd_state_code']]
        return caches['states_by_slug'].get(spec['slug'])

    def _district_from_key(self, district_key, caches: dict):
        state_key, district_slug = district_key
        state = caches['states_by_slug'][state_key]
        return caches['districts_by_slug'][(str(state.id), district_slug)]

    def _subdistrict_from_key(self, subdistrict_key, caches: dict):
        district_key, subdistrict_slug = subdistrict_key
        district = self._district_from_key(district_key, caches)
        return caches['subdistricts_by_slug'][(str(district.id), subdistrict_slug)]

    def _alias_specs(self, row: dict, state_key, district_key, subdistrict_key, village_key) -> list[dict]:
        alias_specs = []
        specs = [
            ('state_aliases', 'state', state_key),
            ('district_aliases', 'district', district_key),
            ('subdistrict_aliases', 'subdistrict', subdistrict_key),
            ('village_aliases', 'village', village_key),
        ]
        language = row.get('alias_language', '').strip() or LocationAlias.Language.UNKNOWN
        for column, level, target_key in specs:
            for alias in self._split_aliases(row.get(column, '')):
                alias_specs.append({'alias': alias, 'language': language, 'level': level, 'target_key': target_key})
        return alias_specs

    def _alias_target(self, spec: dict, caches: dict) -> dict:
        if spec['level'] == 'state':
            return {'state_id': caches['states_by_slug'][spec['target_key']].id}
        if spec['level'] == 'district':
            return {'district_id': self._district_from_key(spec['target_key'], caches).id}
        if spec['level'] == 'subdistrict':
            return {'subdistrict_id': self._subdistrict_from_key(spec['target_key'], caches).id}
        subdistrict = self._subdistrict_from_key(spec['target_key'][0], caches)
        village = caches['villages_by_slug'][(str(subdistrict.id), spec['target_key'][1])]
        return {'village_id': village.id}

    @staticmethod
    def _apply_missing_fields(obj, spec: dict, fields: list[str]) -> bool:
        changed = False
        for field_name in fields:
            value = spec.get(field_name)
            if value not in (None, '') and getattr(obj, field_name, None) in (None, ''):
                setattr(obj, field_name, value)
                changed = True
        if changed:
            obj.updated_at = timezone.now()
        return changed

    def _row_identity(self, row: dict) -> tuple:
        return (
            self._lgd_code(row, 'state') or self._slug(row.get('state_slug'), row.get('state_name_en')),
            self._lgd_code(row, 'district') or self._slug(row.get('district_slug'), row.get('district_name_en')),
            self._lgd_code(row, 'subdistrict') or self._slug(row.get('subdistrict_slug'), row.get('subdistrict_name_en')),
            self._lgd_code(row, 'village') or self._slug(row.get('village_slug'), row.get('village_name_en')),
            normalize_location_text(row.get('village_name_en')),
        )

    @staticmethod
    def _read_headers(path: Path) -> list[str]:
        with path.open(newline='', encoding='utf-8-sig') as handle:
            reader = csv.reader(handle)
            return [LocationImportService._clean_header(column) for column in next(reader, [])]

    def _iter_rows(self, path: Path):
        with path.open(newline='', encoding='utf-8-sig') as handle:
            reader = csv.DictReader(handle)
            reader.fieldnames = [self._clean_header(column) for column in (reader.fieldnames or [])]
            for row in reader:
                yield {self._clean_header(key): self._clean_value(value) for key, value in row.items()}

    @staticmethod
    def _clean_header(value: str) -> str:
        return str(value or '').replace('\ufeff', '').strip()

    @staticmethod
    def _clean_value(value) -> str:
        return str(value or '').replace('\ufeff', '').replace('\u200b', '').strip()

    @staticmethod
    def _track_code(seen: dict, code: str, identity, field_name: str) -> list[str]:
        if not code:
            return []
        if code in seen and seen[code] != identity:
            return [f'duplicate {field_name} with conflicting hierarchy/name']
        seen[code] = identity
        return []

    @staticmethod
    def _lgd_code(row: dict, level: str) -> str:
        return (row.get(f'lgd_{level}_code') or row.get(f'{level}_lgd_code') or row.get(f'{level}_code') or '').strip()

    @staticmethod
    def _legacy_code(row: dict, level: str) -> str | None:
        if row.get(f'lgd_{level}_code') or row.get(f'{level}_lgd_code'):
            return None
        return (row.get(f'{level}_code') or '').strip() or None

    @staticmethod
    def _required(row: dict, key: str) -> str:
        value = (row.get(key) or '').strip()
        if not value:
            raise ValueError(f'{key} is required')
        return value

    @staticmethod
    def _slug(value: str | None, fallback: str | None) -> str:
        from apps.locations.models import _slug_from

        return (value or '').strip() or _slug_from(fallback or '')

    @staticmethod
    def _int(value) -> int:
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _split_aliases(value: str) -> list[str]:
        return [item.strip() for item in str(value or '').split('|') if item.strip()]

    def _build_unsaved_batch(self, path: Path, source_name: str, status: str, validation: LocationValidationReport, created: dict, updated: dict, started: float) -> LocationImportBatch:
        batch = LocationImportBatch(
            source_name=source_name,
            source_file_name=path.name,
            total_rows=validation.total_rows,
            imported_rows=0,
            failed_rows=len(validation.errors),
            status=LocationImportBatch.Status.FAILED if validation.errors else status,
            error_summary=f'{len(validation.errors)} validation error(s). Import stopped.' if validation.errors else '',
            failed_row_details=validation.errors[:500],
            metadata={'dry_run': True, 'validation': validation.as_dict(), 'created': created, 'updated': updated, 'elapsed_ms': self._elapsed_ms(started), 'mode': 'bulk'},
            completed_at=timezone.now(),
        )
        return batch

    def _log_progress(self, processed: int, total: int, started: float) -> None:
        elapsed = max(time.perf_counter() - started, 0.001)
        rate = processed / elapsed
        remaining = max(total - processed, 0)
        eta_seconds = int(remaining / max(rate, 0.001))
        logger.info('location import progress: processed=%s/%s elapsed_seconds=%s rate_rows_per_second=%s eta_seconds=%s', processed, total, round(elapsed, 2), round(rate, 2), eta_seconds)

    @staticmethod
    def _log_batch(label: str, inserted: int, updated: int) -> None:
        logger.info('location import bulk %s: inserted=%s updated=%s', label, inserted, updated)

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.perf_counter() - started) * 1000)

    @staticmethod
    def _estimated_query_count(created: dict, updated: dict) -> int:
        create_batches = sum((count + LocationImportService.BULK_BATCH_SIZE - 1) // LocationImportService.BULK_BATCH_SIZE for count in created.values())
        update_batches = sum((count + LocationImportService.BULK_BATCH_SIZE - 1) // LocationImportService.BULK_BATCH_SIZE for count in updated.values())
        preload_and_reload_queries = 20
        bookkeeping_queries = 3
        return preload_and_reload_queries + bookkeeping_queries + create_batches + update_batches
