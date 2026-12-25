import json

from django.core.management.base import BaseCommand, CommandError

from apps.analytics.retention import run_retention


class Command(BaseCommand):
    help = 'Audit analytics/history retention; deletion requires --execute AND the server enable flag.'

    def add_arguments(self, parser):
        parser.add_argument('--execute', action='store_true')

    def handle(self, *args, **options):
        try:
            report = run_retention(execute=options['execute'])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(report, indent=2))
