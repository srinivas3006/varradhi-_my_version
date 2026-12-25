"""List of regional RSS feeds for Andhra Pradesh / Telangana (Telugu).

Edit this list to add/remove sources. Each entry should include:
- name: short provider name
- url: RSS feed URL
- language: two-letter code
- state: 'Telangana' or 'Andhra Pradesh' or None
"""
REGIONAL_RSS_FEEDS = [
    {
        "name": "Eenadu",
        # Eenadu exposes multiple feed endpoints; try common candidates
        "urls": [
            "https://www.eenadu.net/rss",
            "https://www.eenadu.net/Home/RssFeeds",
            "https://www.eenadu.net/rssfeed.aspx",
        ],
        "language": "te",
        "state": "Andhra Pradesh",
        "district_priority": ["Visakhapatnam", "Vijayawada", "Guntur", "Tirupati"],
    },
    {
        "name": "Sakshi",
        "urls": [
            "https://www.sakshi.com/?service=rss",
            "https://www.sakshi.com/rss.xml",
            "https://www.sakshi.com/rss",
        ],
        "language": "te",
        "state": "Telangana",
        "district_priority": ["Hyderabad", "Warangal", "Karimnagar"],
    },
    {
        "name": "TV9 Telugu",
        "urls": [
            "https://tv9telugu.com/feed/",
            "https://telugu.samayam.com/rss.cms",
        ],
        "language": "te",
        "state": None,
        "district_priority": ["Hyderabad", "Visakhapatnam"],
    },
    {
        "name": "NTV Telugu",
        "urls": [
            "https://ntvtelugu.com/feed/",
            "https://www.ntv.co.in/rss",
        ],
        "language": "te",
        "state": None,
        "district_priority": ["Hyderabad", "Khammam"],
    },
    # NOTE: ABN AndhraJyothi RSS removed from active sources due to persistent 404
    # (ABN YouTube ingestion remains enabled in youtube_sources.py).
    # For operational visibility we record the disabled source below in
    # `DISABLED_RSS_SOURCES` with a human-readable reason.
    {
        "name": "Great Andhra",
        "urls": [
            "https://www.greatandhra.com/feed/",
            "https://www.greatandhra.com/rss",
        ],
        "language": "te",
        "state": None,
        "district_priority": [],
    },
    {
        "name": "Telangana Today",
        "urls": ["https://telanganatoday.com/feed/"],
        "language": "en",
        "state": "Telangana",
        "district_priority": ["Hyderabad"],
    },
]

# Disabled sources kept for operational awareness; not used by ingestion code.
DISABLED_RSS_SOURCES = [
    {
        "name": "ABN AndhraJyothi",
        "reason": "ABN RSS endpoints returning persistent 404",
        "notes": "RSS disabled 2026-05-29; YouTube ingestion remains active",
    },
]
