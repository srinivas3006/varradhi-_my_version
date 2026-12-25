from __future__ import annotations

import csv
import json
import time
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.articles.models import Article
from apps.locations.services.location_reference_service import LocationReferenceService
from apps.locations.services.location_resolver_service import LocationResolverService, MatchType


class Command(BaseCommand):
    help = 'Backfill Article canonical location references from legacy location text.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Resolve and report without writing changes.')
        parser.add_argument('--batch-size', type=int, default=500, help='Rows per transaction batch. Default: 500.')
        parser.add_argument('--limit', type=int, default=0, help='Maximum articles to inspect. Default: all.')
        parser.add_argument('--resume', type=str, default='', help='Resume after this article UUID, ordered by id.')
        parser.add_argument('--article-id', type=str, default='', help='Only inspect one article UUID.')
        parser.add_argument('--only-unresolved', action='store_true', help='Only inspect articles with no canonical location reference.')
        parser.add_argument('--report', type=str, default='', help='Report path prefix, .json/.csv path, or directory.')

    def handle(self, *args, **options):
        started = time.monotonic()
        batch_size = max(1, int(options['batch_size'] or 500))
        resolver = LocationResolverService()
        queryset = self._queryset(options)
        total = queryset.count()
        if options['limit']:
            queryset = queryset[: int(options['limit'])]
            total = min(total, int(options['limit']))

        rows = []
        stats = Counter(total_articles=total)
        errors = []
        pending_updates = []

        self.stdout.write(f'Article location backfill started. dry_run={options["dry_run"]} total={total} batch_size={batch_size}')

        for article in queryset.iterator(chunk_size=batch_size):
            legacy = self._legacy_payload(article)
            try:
                resolution = resolver.resolve_article(article)
                row = resolution.as_report_row(article_id=article.id, legacy=legacy)
                rows.append(row)
                stats[resolution.match_type.lower()] += 1

                if self._already_has_canonical(article):
                    stats['skipped'] += 1
                    row['action'] = 'skipped_existing_canonical'
                    continue
                if not resolution.resolved:
                    stats['unresolved' if resolution.match_type != MatchType.AMBIGUOUS else 'ambiguous'] += 1
                    row['action'] = 'skipped_unresolved'
                    continue

                payload = resolution.canonical_payload()
                LocationReferenceService.sync_payload(payload)
                row['action'] = 'would_update' if options['dry_run'] else 'updated'
                pending_updates.append((article.id, payload))
                stats['resolved'] += 1

                if len(pending_updates) >= batch_size:
                    self._flush(pending_updates, dry_run=options['dry_run'])
                    stats['updated'] += 0 if options['dry_run'] else len(pending_updates)
                    pending_updates.clear()
            except Exception as exc:  # keep long-running production job moving
                stats['errors'] += 1
                error = {'article_id': str(article.id), 'error': str(exc)}
                errors.append(error)
                rows.append({**self._empty_row(article.id, legacy), 'action': 'error', 'reason': str(exc)})

        if pending_updates:
            self._flush(pending_updates, dry_run=options['dry_run'])
            stats['updated'] += 0 if options['dry_run'] else len(pending_updates)

        elapsed = time.monotonic() - started
        summary = {
            'total_articles': total,
            'resolved': stats['resolved'],
            'unresolved': stats['unresolved'],
            'ambiguous': stats['ambiguous'],
            'skipped': stats['skipped'],
            'updated': stats['updated'],
            'errors': stats['errors'],
            'elapsed_seconds': round(elapsed, 3),
            'rows_per_second': round(total / elapsed, 3) if elapsed else total,
            'confidence_distribution': dict(Counter(str(row.get('confidence', 0.0)) for row in rows)),
            'match_type_distribution': {key: value for key, value in stats.items() if key not in {'total_articles', 'resolved', 'unresolved', 'ambiguous', 'skipped', 'updated', 'errors'}},
            'top_unresolved_names': self._top_unresolved(rows),
            'errors_detail': errors[:500],
            'dry_run': bool(options['dry_run']),
        }

        report_paths = self._write_reports(options.get('report') or '', summary, rows)
        self.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False))
        if report_paths:
            self.stdout.write(f'Reports written: {report_paths}')

    def _queryset(self, options):
        queryset = Article.all_objects.all().order_by('id').only(
            'id', 'state', 'district', 'metadata', 'location_tags',
            'canonical_state_id', 'canonical_district_id', 'canonical_subdistrict_id', 'canonical_village_id',
        )
        if options.get('article_id'):
            queryset = queryset.filter(id=options['article_id'])
        if options.get('resume'):
            queryset = queryset.filter(id__gt=options['resume'])
        if options.get('only_unresolved'):
            queryset = queryset.filter(
                canonical_state__isnull=True,
                canonical_district__isnull=True,
                canonical_subdistrict__isnull=True,
                canonical_village__isnull=True,
            )
        return queryset

    @staticmethod
    def _already_has_canonical(article) -> bool:
        return any([
            article.canonical_state_id,
            article.canonical_district_id,
            article.canonical_subdistrict_id,
            article.canonical_village_id,
        ])

    @staticmethod
    def _legacy_payload(article) -> dict:
        metadata = article.metadata or {}
        return {
            'state': article.state or '',
            'district': article.district or '',
            'subdistrict': metadata.get('subdistrict') or '',
            'village': metadata.get('village') or '',
            'city': metadata.get('city') or '',
            'location_tags': article.location_tags or [],
        }

    @staticmethod
    def _flush(updates, *, dry_run: bool) -> None:
        if dry_run or not updates:
            return
        with transaction.atomic():
            for article_id, payload in updates:
                fields = {
                    'canonical_state': payload.get('canonical_state'),
                    'canonical_district': payload.get('canonical_district'),
                    'canonical_subdistrict': payload.get('canonical_subdistrict'),
                    'canonical_village': payload.get('canonical_village'),
                    'state': payload.get('state'),
                    'district': payload.get('district'),
                    'metadata': payload.get('metadata'),
                    'location_tags': payload.get('location_tags'),
                    'is_regional': payload.get('is_regional', True),
                }
                Article.all_objects.filter(id=article_id).update(**fields)

    @staticmethod
    def _empty_row(article_id, legacy: dict) -> dict:
        return {
            'article_id': str(article_id),
            'resolved': False,
            'level': '',
            'confidence': 0.0,
            'match_type': 'ERROR',
            'matched_id': '',
            'matched_name': '',
            'reason': '',
            'state': legacy.get('state', ''),
            'district': legacy.get('district', ''),
            'subdistrict': legacy.get('subdistrict', ''),
            'village': legacy.get('village', ''),
            'city': legacy.get('city', ''),
        }

    @staticmethod
    def _top_unresolved(rows):
        values = []
        for row in rows:
            if row.get('resolved'):
                continue
            values.extend([row.get('village'), row.get('subdistrict'), row.get('district'), row.get('state')])
        return Counter(value for value in values if value).most_common(25)

    def _write_reports(self, report_option: str, summary: dict, rows: list[dict]) -> dict:
        if not report_option:
            return {}
        path = Path(report_option)
        if path.suffix.lower() in {'.json', '.csv'}:
            base = path.with_suffix('')
        elif path.exists() and path.is_dir():
            base = path / 'article_location_backfill_report'
        elif str(report_option).endswith(('/', '\\')):
            path.mkdir(parents=True, exist_ok=True)
            base = path / 'article_location_backfill_report'
        else:
            base = path
        base.parent.mkdir(parents=True, exist_ok=True)
        json_path = base.with_suffix('.json')
        csv_path = base.with_suffix('.csv')
        json_path.write_text(json.dumps({'summary': summary, 'rows': rows}, indent=2, ensure_ascii=False), encoding='utf-8')
        with csv_path.open('w', newline='', encoding='utf-8') as handle:
            fieldnames = ['article_id', 'resolved', 'level', 'confidence', 'match_type', 'matched_id', 'matched_name', 'reason', 'action', 'state', 'district', 'subdistrict', 'village', 'city']
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row.get(key, '') for key in fieldnames})
        return {'json': str(json_path), 'csv': str(csv_path)}