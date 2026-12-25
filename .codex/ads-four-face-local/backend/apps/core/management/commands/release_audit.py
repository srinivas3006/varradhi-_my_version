from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from apps.core.services.release_verification_service import ReleaseAuditService
from apps.core.utils.logging import structured_log


class Command(BaseCommand):
    help = 'Run release lockdown audit and go-live certification checks.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--json',
            action='store_true',
            help='Print full release audit payload as JSON.',
        )
        parser.add_argument(
            '--fail-on-warn',
            action='store_true',
            help='Return a failing exit code when the audit contains warnings.',
        )

    def handle(self, *args, **options):
        payload = ReleaseAuditService().run()
        status = payload['status']
        if options.get('json'):
            self.stdout.write(json.dumps(payload, default=str, indent=2))
        else:
            self.stdout.write(f"{status}: release_audit")
            self.stdout.write(f"environment: {payload['summaries']['environment']}")
            self.stdout.write(f"storage: {payload['summaries']['storage']}")
            self.stdout.write(f"database: {payload['summaries']['database']}")
            self.stdout.write(f"cache: {payload['summaries']['cache']}")
            self.stdout.write(f"celery: {payload['summaries']['celery']}")
            self.stdout.write(f"youtube: {payload['summaries']['youtube']}")
            self.stdout.write(f"search: {payload['summaries']['search']}")
            self.stdout.write(f"notifications: {payload['summaries']['notifications']}")
            self.stdout.write(f"ugc: {payload['summaries']['ugc']}")
            self.stdout.write(f"admin_api: {payload['summaries']['admin_api']}")
            for finding in payload['findings']:
                writer = self.stderr if finding['status'] == 'FAIL' else self.stdout
                writer.write(f"{finding['status']}: {finding['code']} - {finding['detail']}")

        structured_log('info' if status == 'PASS' else 'warning' if status == 'WARN' else 'error', 'release_audit_command_completed', status=status)
        if status == 'FAIL' or (options.get('fail_on_warn') and status == 'WARN'):
            raise SystemExit(1)
