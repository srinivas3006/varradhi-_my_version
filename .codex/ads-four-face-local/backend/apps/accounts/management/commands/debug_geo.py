from django.core.management.base import BaseCommand
import json
from typing import Optional

from apps.accounts.geo_service import reverse_geocode


class Command(BaseCommand):
    help = 'Debug reverse geocode output for given lat/lon'

    def add_arguments(self, parser):
        parser.add_argument('--lat', type=float, required=True, help='Latitude')
        parser.add_argument('--lon', type=float, required=True, help='Longitude')
        parser.add_argument('--timeout', type=int, default=3, help='Geocoder timeout in seconds')

    def handle(self, *args, **options):
        lat = options.get('lat')
        lon = options.get('lon')
        timeout = options.get('timeout')

        self.stdout.write(f'Running reverse_geocode for {lat},{lon} (timeout={timeout})')
        res = reverse_geocode(lat, lon, timeout=timeout)

        raw = res.get('raw_address') if isinstance(res, dict) else None

        self.stdout.write('\nRAW RESPONSE:')
        try:
            self.stdout.write(json.dumps(raw, indent=2, ensure_ascii=False))
        except Exception:
            self.stdout.write(str(raw))

        self.stdout.write('\nNORMALIZED RESULT:')
        # show main compatibility keys
        keys = ['village', 'city', 'subdistrict', 'district', 'state', 'country']
        for k in keys:
            self.stdout.write(f'{k}: {res.get(k)}')

        self.stdout.write('\nCANDIDATES:')
        for c in res.get('candidates', []) or []:
            self.stdout.write(f"- {c.get('name')} ({c.get('type')}) score={c.get('score')}")

        self.stdout.write('\nCONFIDENCE:')
        self.stdout.write(str(res.get('location_confidence')))
