from __future__ import annotations

import os
from typing import Any

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Check presence of external API keys (NEWS_API_KEY, GNEWS_API_KEY, YOUTUBE_API_KEY)'

    def handle(self, *args: Any, **options: Any) -> None:
        from django.conf import settings

        keys = {
            'NEWS_API_KEY': getattr(settings, 'NEWS_API_KEY', None) or os.environ.get('NEWS_API_KEY'),
            'GNEWS_API_KEY': getattr(settings, 'GNEWS_API_KEY', None) or os.environ.get('GNEWS_API_KEY'),
            'YOUTUBE_API_KEY': getattr(settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY'),
        }

        ok = False
        for name, val in keys.items():
            if val:
                self.stdout.write(self.style.SUCCESS(f'{name}: configured'))
                ok = True
            else:
                self.stdout.write(self.style.ERROR(f'{name}: MISSING'))

        if not ok:
            self.stdout.write('No API keys configured. Please set NEWS_API_KEY or GNEWS_API_KEY in .env')
