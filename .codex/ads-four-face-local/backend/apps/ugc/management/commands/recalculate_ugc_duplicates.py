from django.core.management.base import BaseCommand

from apps.ugc.models import UserNewsSubmission
from apps.ugc.services.duplicate_service import DuplicateService


class Command(BaseCommand):
    help = 'Recalculate UGC duplicate scores. Runs as a dry run unless --apply is supplied.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--limit', type=int, default=None)

    def handle(self, *args, **options):
        apply_changes = options['apply']
        queryset = UserNewsSubmission.objects.order_by('created_at')
        if options['limit'] is not None:
            queryset = queryset[:max(options['limit'], 0)]

        scanned = flagged = changed = 0
        for submission in queryset.iterator(chunk_size=200):
            result = DuplicateService.recalculate(submission, save=False)
            scanned += 1
            flagged += int(result.review_required)
            row_changed = (
                submission.duplicate_score != result.duplicate_score
                or submission.duplicate_matches != result.duplicate_matches
                or submission.duplicate_flagged != result.review_required
            )
            changed += int(row_changed)
            if apply_changes and row_changed:
                submission.duplicate_score = result.duplicate_score
                submission.duplicate_matches = result.duplicate_matches
                submission.duplicate_flagged = result.review_required
                submission.save(update_fields=[
                    'duplicate_score',
                    'duplicate_matches',
                    'duplicate_flagged',
                    'updated_at',
                ])

        mode = 'APPLY' if apply_changes else 'DRY RUN'
        self.stdout.write(
            f'UGC duplicate recalculation {mode}: '
            f'scanned={scanned}, flagged={flagged}, changed={changed}'
        )
        if not apply_changes:
            self.stdout.write('No rows changed. Re-run with --apply after reviewing this report.')
