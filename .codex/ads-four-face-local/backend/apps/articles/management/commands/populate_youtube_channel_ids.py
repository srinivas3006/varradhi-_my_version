"""Populate `apps.articles.youtube_sources.YOUTUBE_CHANNELS` with real channel IDs.

This command attempts to resolve channel handles/URLs using the YouTube Data API
(search endpoint) and then updates `youtube_sources.py` in-place replacing the
`channel_id` values. It requires `YOUTUBE_API_KEY` to be set in Django settings
or the environment.

Usage:
    python manage.py populate_youtube_channel_ids

Notes:
- The command is conservative: it will only overwrite empty `channel_id` values.
- It emits structured_log events `youtube_channel_valid`, `youtube_channel_invalid`,
  and `youtube_channel_skipped` for observability.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from django.core.management.base import BaseCommand
from django.conf import settings
import requests

from apps.core.utils.logging import structured_log
from apps.articles import youtube_sources

YOUTUBE_SEARCH_URL = 'https://www.googleapis.com/youtube/v3/search'


def extract_handle_from_url(url: str) -> str:
    if not url:
        return ''
    # common forms: https://www.youtube.com/@handle, /channel/UCxxx, /c/Name, /user/Name
    try:
        m = re.search(r"/@([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
        m = re.search(r"/channel/([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
        m = re.search(r"/(?:c|user)/([A-Za-z0-9_\-]+)", url)
        if m:
            return m.group(1)
    except Exception:
        pass
    return url


class Command(BaseCommand):
    help = 'Resolve and populate YouTube channel IDs in apps.articles.youtube_sources'

    def handle(self, *args, **options):
        api_key = getattr(settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY')
        if not api_key:
            self.stdout.write(self.style.ERROR('YOUTUBE_API_KEY is not set in settings or environment'))
            return

        # load current channels
        channels = youtube_sources.YOUTUBE_CHANNELS
        changed = False

        for ch in channels:
            name = ch.get('name')
            current_id = (ch.get('channel_id') or '').strip()
            url = ch.get('channel_url') or ''
            if current_id:
                structured_log('info', 'youtube_channel_valid', channel=name, channel_id=current_id)
                self.stdout.write(self.style.SUCCESS(f'{name}: already has id {current_id}'))
                continue

            handle = extract_handle_from_url(url)
            if not handle:
                structured_log('warning', 'youtube_channel_skipped', channel=name, channel_url=url)
                self.stdout.write(self.style.WARNING(f'{name}: no handle could be extracted from {url}'))
                continue

            params = {
                'part': 'snippet',
                'q': handle,
                'type': 'channel',
                'maxResults': 5,
                'key': api_key,
            }

            try:
                resp = requests.get(YOUTUBE_SEARCH_URL, params=params, timeout=10)
                resp.raise_for_status()
                data = resp.json()
                items = data.get('items') or []
                found_id: Optional[str] = None
                for it in items:
                    cid = it.get('id', {}).get('channelId')
                    title = (it.get('snippet') or {}).get('title') or ''
                    if not cid:
                        continue
                    # prefer exact handle/title match
                    if handle.lower() in title.lower() or handle.lower() in (url or '').lower():
                        found_id = cid
                        break
                    if not found_id:
                        found_id = cid

                if not found_id:
                    structured_log('warning', 'youtube_channel_invalid', channel=name, channel_url=url)
                    self.stdout.write(self.style.ERROR(f'{name}: could not resolve channel id for {handle}'))
                    continue

                # update in-memory structure
                ch['channel_id'] = found_id
                structured_log('info', 'youtube_channel_valid', channel=name, channel_id=found_id)
                self.stdout.write(self.style.SUCCESS(f'{name}: resolved channel_id={found_id}'))
                changed = True
            except requests.RequestException as exc:
                structured_log('error', 'youtube_resolve_error', channel=name, channel_url=url, error=str(exc))
                self.stdout.write(self.style.ERROR(f'{name}: network/error resolving {handle}: {exc}'))
                continue
            except Exception as exc:
                structured_log('error', 'youtube_resolve_error', channel=name, channel_url=url, error=str(exc))
                self.stdout.write(self.style.ERROR(f'{name}: unexpected error: {exc}'))
                continue

        if changed:
            # write back to youtube_sources.py by rendering a canonical Python representation
            target = Path(youtube_sources.__file__).resolve()
            try:
                # load original file and replace the YOUTUBE_CHANNELS block by simple JSON-ish dump
                # We'll preserve the file header and then write the list using Python syntax
                text = target.read_text(encoding='utf-8')
                # naive replace: locate start of YOUTUBE_CHANNELS = [
                idx = text.find('YOUTUBE_CHANNELS = [')
                if idx == -1:
                    self.stdout.write(self.style.ERROR('Could not locate YOUTUBE_CHANNELS assignment in file'))
                    return
                prefix = text[:idx]
                # build new block
                import pprint
                block = 'YOUTUBE_CHANNELS = ' + pprint.pformat(channels, width=120) + '\n\n'
                new_text = prefix + block
                target.write_text(new_text, encoding='utf-8')
                self.stdout.write(self.style.SUCCESS(f'Updated {target} with resolved channel IDs'))
            except Exception as exc:
                self.stdout.write(self.style.ERROR(f'Failed to write updates: {exc}'))
        else:
            self.stdout.write(self.style.NOTICE('No changes; all channels had IDs or none were resolved'))
