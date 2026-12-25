from django.core.management.base import BaseCommand, CommandError

from apps.locations.services.geonames_enrichment_service import GeoNamesVillageEnrichmentService


class Command(BaseCommand):
    help = 'Backfill coordinates on existing villages from a GeoNames postal-code dump.'

    def add_arguments(self, parser):
        parser.add_argument('geonames_path')
        parser.add_argument(
            '--state',
            action='append',
            dest='states',
            help='Limit matching to a state name. Repeat for multiple states.',
        )
        parser.add_argument('--minimum-accuracy', type=int, default=4)
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Persist matched coordinates. Without this flag the command is a dry run.',
        )

    def handle(self, *args, **options):
        try:
            result = GeoNamesVillageEnrichmentService().enrich(
                options['geonames_path'],
                apply=options['apply'],
                minimum_accuracy=options['minimum_accuracy'],
                states=options.get('states'),
            )
        except Exception as exc:
            raise CommandError(str(exc)) from exc

        mode = 'APPLY' if options['apply'] else 'DRY RUN'
        self.stdout.write(
            self.style.SUCCESS(
                f'GeoNames village enrichment {mode}: '
                f'source_rows={result.source_rows}, eligible_rows={result.eligible_rows}, '
                f'database_villages={result.database_villages}, matched={result.matched}, '
                f'hierarchy_matches={result.hierarchy_matches}, '
                f'district_fallback_matches={result.district_fallback_matches}, '
                f'update_candidates={result.update_candidates}, updated={result.updated}, '
                f'existing_coordinates={result.existing_coordinates}, '
                f'ambiguous={result.ambiguous}, unmatched={result.unmatched}, '
                f'invalid_rows={result.invalid_rows}'
            )
        )
        if not options['apply']:
            self.stdout.write('No database rows were changed. Re-run with --apply after reviewing this report.')
