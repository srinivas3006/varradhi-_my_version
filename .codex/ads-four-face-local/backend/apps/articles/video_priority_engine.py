from datetime import datetime, timedelta

BREAKING_KEYWORDS_EN = [
    'breaking', 'live', 'alert', 'emergency', 'election', 'accident'
]

BREAKING_KEYWORDS_TE = [
    'బ్రేకింగ్', 'సీఎం', 'ఎన్నికలు', 'ప్రమాదం', 'హైదరాబాద్', 'తెలంగాణ', 'ఆంధ్రప్రదేశ్'
]


def _is_breaking_title(title: str) -> bool:
    if not title:
        return False
    lt = title.lower()
    for kw in BREAKING_KEYWORDS_EN:
        if kw in lt:
            return True
    for kw in BREAKING_KEYWORDS_TE:
        if kw in title:
            return True
    return False


def compute_video_priority(video) -> int:
    """Compute integer video_priority according to rules.

    Priority buckets (base):
    - live: 1000
    - breaking: 900
    - trending: 700
    - latest (24h): 500
    - stale/old: 200

    Boosts: add small boost by views_count / 10000
    """
    LIVE_BOOST = 5000
    try:
        if getattr(video, 'is_live', False):
            return 1000 + LIVE_BOOST
        if getattr(video, 'is_breaking', False):
            return 900
        if getattr(video, 'is_trending', False):
            base = 700
        else:
            # published within 24 hours
            pub = getattr(video, 'published_at', None)
            if pub and isinstance(pub, datetime):
                if pub >= datetime.utcnow() - timedelta(hours=24):
                    base = 500
                else:
                    base = 200
            else:
                base = 200

        # small boost from views
        try:
            views = int(getattr(video, 'views_count', 0) or 0)
            boost = min(200, views // 10000)
        except Exception:
            boost = 0
        return base + boost
    except Exception:
        return 200


def detect_and_mark_breaking(video):
    """Check title/description for breaking keywords; return bool."""
    try:
        title = getattr(video, 'title', '') or ''
        desc = getattr(video, 'description', '') or ''
        if _is_breaking_title(title) or _is_breaking_title(desc):
            return True
    except Exception:
        pass
    return False
