"""Bound raw tracking storage without changing campaign aggregate counters."""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.ads.models import AdDeliveryEvent, AdExposure, AdOpportunity


class Command(BaseCommand):
    help = 'Preview raw ad tracking older than 90 days; --execute deletes in bounded batches.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=90)
        parser.add_argument('--execute', action='store_true')

    def handle(self, *args, **options):
        if options['days'] < 2:
            raise CommandError('Retention must be at least 2 days.')
        cutoff = timezone.now() - timedelta(days=options['days'])
        events = AdDeliveryEvent.objects.filter(created_at__lt=cutoff).filter(
            Q(exposure__isnull=True) | Q(exposure__expires_at__lt=cutoff),
        ).exclude(exposure__campaign__isnull=False,
                  created_at__gte=timezone.now() - timedelta(days=7))
        exposures = AdExposure.objects.filter(expires_at__lt=cutoff, addeliveryevent__isnull=True,
                                               conversions__isnull=True)
        opportunities = AdOpportunity.objects.filter(created_at__lt=cutoff)
        self.stdout.write(f'Events: {events.count()}; opportunities: {opportunities.count()}')
        if not options['execute']:
            self.stdout.write('Preview only. Use --execute to purge; campaign totals are preserved.')
            return
        for queryset in (events, exposures, opportunities):
            while True:
                ids = list(queryset.order_by('pk').values_list('pk', flat=True)[:500])
                if not ids:
                    break
                with transaction.atomic():
                    queryset.model.objects.filter(pk__in=ids).delete()
        self.stdout.write('Raw tracking purged; campaign totals preserved.')
