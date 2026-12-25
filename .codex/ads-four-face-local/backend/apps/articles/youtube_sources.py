"""Trusted Telugu regional YouTube channels.

This file contains a curated list of Telugu regional news channels that the
ingest pipeline will poll for live streams. For production safety we store
explicit `channel_id` values (YouTube channel IDs). If you don't have an
API key to resolve them programmatically, leave `channel_id` as an empty
string and run the management command `populate_youtube_channel_ids` which
will resolve handles to IDs using `settings.YOUTUBE_API_KEY` and update this
file in-place.

Fields:
- name: Human-friendly name
- channel_id: YouTube channel ID (starts with 'UC') — required for polling
- channel_url: original channel URL / handle
- language: ISO 639-1 code
- state: Andhra Pradesh / Telangana when applicable
- priority: integer used to bias sort_order (higher = more prominent)
- is_regional: whether this is a regional (Telugu) source
"""

YOUTUBE_CHANNELS = [{'channel_id': 'UCPXTXMecYqnRKNdqdVOGSFg',
  'channel_url': 'https://www.youtube.com/@TV9Telugu',
  'is_regional': True,
  'language': 'te',
  'name': 'TV9 Telugu',
  'priority': 100,
  'state': 'Telangana'},
 {'channel_id': 'UCumtYpCY26F6Jr3satUgMvA',
  'channel_url': 'https://www.youtube.com/@ntvnews',
  'is_regional': True,
  'language': 'te',
  'name': 'NTV Telugu',
  'priority': 95,
  'state': 'Telangana'},
 {'channel_id': 'UCDCMjD1XIAsCZsYHNMGVcog',
  'channel_url': 'https://www.youtube.com/@V6NewsTelugu',
  'is_regional': True,
  'language': 'te',
  'name': 'V6 News',
  'priority': 90,
  'state': 'Telangana'},
 {'channel_id': 'UCZ9m4KOh8Ei60428xeGYDCQ',
  'channel_url': 'https://www.youtube.com/@sakshitelevision',
  'is_regional': True,
  'language': 'te',
  'name': 'Sakshi TV',
  'priority': 85,
  'state': 'Telangana'},
 {'channel_id': 'UCu6edg8_eu3-A8ylgaWereA',
  'channel_url': 'https://www.youtube.com/@TNewsTelugu',
  'is_regional': True,
  'language': 'te',
  'name': 'T News',
  'priority': 80,
  'state': 'Telangana'},
 {'channel_id': 'UC_2irx_BQR7RsBKmUV9fePQ',
  'channel_url': 'https://www.youtube.com/@abntelugu',
  'is_regional': True,
  'language': 'te',
  'name': 'ABN AndhraJyothi',
  'priority': 75,
  'state': 'Andhra Pradesh'},
 {'channel_id': 'UCNZOrs1QBt8cJnv9ud96qRA',
  'channel_url': 'https://www.youtube.com/@HMTVnews',
  'is_regional': True,
  'language': 'te',
  'name': 'HM TV',
  'priority': 70,
  'state': 'Telangana'},
 {'channel_id': 'UCueYkfaSk8GbBeDXvCcQ_vQ',
  'channel_url': 'https://www.youtube.com/@studionnews',
  'is_regional': True,
  'language': 'te',
  'name': 'Studio N',
  'priority': 65,
  'state': 'Andhra Pradesh'}]

