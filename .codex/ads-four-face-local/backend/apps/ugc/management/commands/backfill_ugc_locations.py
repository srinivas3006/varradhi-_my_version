from __future__ import annotations

import csv
import json
import time
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.locations.services.location_reference_service import LocationReferenceService
from apps.locations.services.location_resolver_service import LocationResolverService
from apps.ugc.models import UserNewsSubmission


class Command(BaseCommand):
    help = 'Resolve legacy UGC submission locations into canonical Location Master references.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Resolve and report without writing changes.')
        parser.add_argument('--batch-size', type=int, default=500, help='Rows per transaction batch. Default 500.')
        parser.add_argument('--limit', type=int, help='Maximum submissions to inspect.')
        parser.add_argument('--resume', action='store_true', help='Skip IDs already present in the report file.')
        parser.add_argument('--submission-id', help='Resolve one submission by UUID.')
        parser.add_argument('--only-unresolved', action='store_true', help='Only process submissions without canonical references.')
        parser.add_argument('--report', default='ugc_location_backfill_report.json', help='JSON report output path.')

    def handle(self, *args, **options):
        started = time.monotonic()
        dry_run = bool(options['dry_run'])
        batch_size = max(1, int(options['batch_size'] or 500))
        report_path = Path(options['report'])
        processed_ids = self._processed_ids(report_path) if options['resume'] else set()
        resolver = LocationResolverService()
        queryset = self._queryset(options).order_by('created_at', 'id')
        if processed_ids:
            queryset = queryset.exclude(id__in=processed_ids)
        if options.get('limit'):
            queryset = queryset[: int(options['limit'])]

        total = 0
        updated = 0
        skipped = 0
        errors = 0
        rows = []
        confidence = Counter()
        buffer = []

        for submission in queryset.iterator(chunk_size=batch_size):
            total += 1
            try:
                row, should_update = self._resolve_submission(submission, resolver)
                confidence[row['match_type']] += 1
                rows.append(row)
                if should_update:
                    buffer.append((submission, row.pop('_update_payload', {})))
                else:
                    skipped += 1
            except Exception as exc:
                errors += 1
                rows.append({
                    'submission_id': str(submission.id),
                    'resolved': False,
                    'match_type': 'ERROR',
                    'confidence': 0,
                    'reason': str(exc),
                    'state': submission.state,
                    'district': submission.district,
                    'subdistrict': submission.subdistrict,
                    'village': submission.village,
                    'payload': {},
                })
            if len(buffer) >= batch_size:
                updated += self._flush(buffer, dry_run=dry_run)
                buffer = []
        updated += self._flush(buffer, dry_run=dry_run)

        elapsed = time.monotonic() - started
        report = {
            'dry_run': dry_run,
            'generated_at': timezone.now().isoformat(),
            'total_submissions': total,
            'resolved': sum(1 for row in rows if row.get('resolved')),
            'unresolved': sum(1 for row in rows if row.get('match_type') == 'NOT_FOUND'),
            'ambiguous': sum(1 for row in rows if row.get('match_type') == 'AMBIGUOUS'),
            'skipped': skipped,
            'updated': 0 if dry_run else updated,
            'errors': errors,
            'elapsed_seconds': round(elapsed, 3),
            'rows_per_second': round(total / elapsed, 2) if elapsed else total,
            'confidence_distribution': dict(confidence),
            'top_unresolved_names': self._top_unresolved(rows),
            'rows': rows,
        }
        self._write_reports(report_path, report)
        self.stdout.write(self.style.SUCCESS(
            f'UGC location backfill complete. total={total} resolved={report["resolved"]} '
            f'updated={report["updated"]} dry_run={dry_run} report={report_path}'
        ))

    def _queryset(self, options):
        queryset = UserNewsSubmission.objects.select_related(
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
        )
        if options.get('submission_id'):
            queryset = queryset.filter(id=options['submission_id'])
        if options.get('only_unresolved'):
            queryset = queryset.filter(
                canonical_state__isnull=True,
                canonical_district__isnull=True,
                canonical_subdistrict__isnull=True,
                canonical_village__isnull=True,
            )
        return queryset

    def _resolve_submission(self, submission, resolver: LocationResolverService) -> tuple[dict, bool]:
        legacy = {
            'state': submission.state,
            'district': submission.district,
            'subdistrict': submission.subdistrict,
            'village': submission.village,
        }
        resolution = resolver.resolve_legacy(legacy)
        payload = {}
        should_update = False
        if resolution.resolved and resolution.confidence >= 0.9:
            payload = resolution.canonical_payload()
            canonical = LocationReferenceService.validate_values(
                state=payload.get('canonical_state'),
                district=payload.get('canonical_district'),
                subdistrict=payload.get('canonical_subdistrict'),
                village=payload.get('canonical_village'),
            )
            payload = {
                'canonical_state': canonical.state if canonical.state and not any([canonical.district, canonical.subdistrict, canonical.village]) else None,
                'canonical_district': canonical.district if canonical.district and not any([canonical.subdistrict, canonical.village]) else None,
                'canonical_subdistrict': canonical.subdistrict if canonical.subdistrict and not canonical.village else None,
                'canonical_village': canonical.village,
            }
            should_update = any(getattr(submission, key) != value for key, value in payload.items())
        row = resolution.as_report_row(article_id=submission.id, legacy=legacy)
        row['submission_id'] = row.pop('article_id')
        row['payload'] = {key: str(getattr(value, 'id', '') or '') for key, value in payload.items()}
        row['_update_payload'] = payload
        return row, should_update

    @staticmethod
    def _flush(buffer, *, dry_run: bool) -> int:
        if dry_run or not buffer:
            return 0
        with transaction.atomic():
            for submission, payload in buffer:
                for field, value in payload.items():
                    setattr(submission, field, value)
                submission.save(update_fields=[*payload.keys(), 'updated_at'])
        return len(buffer)

    @staticmethod
    def _processed_ids(report_path: Path) -> set[str]:
        if not report_path.exists():
            return set()
        try:
            data = json.loads(report_path.read_text(encoding='utf-8'))
        except Exception:
            return set()
        return {str(row.get('submission_id')) for row in data.get('rows', []) if row.get('submission_id')}

    @staticmethod
    def _top_unresolved(rows) -> list[dict]:
        counter = Counter()
        for row in rows:
            if row.get('resolved'):
                continue
            key = ' / '.join(str(row.get(field, '') or '').strip() for field in ['state', 'district', 'subdistrict', 'village']).strip(' /')
            if key:
                counter[key] += 1
        return [{'name': name, 'count': count} for name, count in counter.most_common(20)]

    @staticmethod
    def _write_reports(report_path: Path, report: dict) -> None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        serializable = dict(report)
        serializable['rows'] = [{key: value for key, value in row.items() if key != 'payload'} for row in report['rows']]
        report_path.write_text(json.dumps(serializable, indent=2, ensure_ascii=False), encoding='utf-8')
        csv_path = report_path.with_suffix('.csv')
        fieldnames = ['submission_id', 'resolved', 'level', 'confidence', 'match_type', 'matched_id', 'matched_name', 'reason', 'state', 'district', 'subdistrict', 'village']
        with csv_path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in report['rows']:
                writer.writerow({field: row.get(field, '') for field in fieldnames})

