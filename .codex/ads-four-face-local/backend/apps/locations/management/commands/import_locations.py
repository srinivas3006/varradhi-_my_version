from django.core.management.base import BaseCommand, CommandError

from apps.locations.models import LocationImportBatch
from apps.locations.services.import_service import LocationImportService


class Command(BaseCommand):
    help = 'Import canonical locations from a CSV file.'

    def add_arguments(self, parser):
        parser.add_argument('csv_path')
        parser.add_argument('--source-name', default='csv')
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        try:
            result = LocationImportService().import_csv(
                options['csv_path'],
                source_name=options['source_name'],
                dry_run=options['dry_run'],
            )
        except Exception as exc:
            raise CommandError(str(exc)) from exc

        batch = result.batch
        message = (
            f'Location import {batch.status}: total={batch.total_rows}, '
            f'imported={batch.imported_rows}, failed={batch.failed_rows}, '
            f'duplicates={batch.metadata.get("duplicates_skipped", batch.metadata.get("validation", {}).get("duplicate_rows", 0))}, '
            f'created={result.created}, batch_id={batch.id if not batch._state.adding else None}'
        )
        if batch.status == LocationImportBatch.Status.FAILED:
            raise CommandError(message)
        self.stdout.write(self.style.SUCCESS(message))
