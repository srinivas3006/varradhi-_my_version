"""
Priority scoring engine for articles.
Computes `priority_score` based on classification, recency, breaking, trending, and category.
"""
from datetime import datetime, timezone

BREAKING_RECENCY_SECONDS = 3600  # 1 hour


def compute_priority(base_score: int, matched_keywords: list, state: str | None, district: str | None, published_at: datetime, category_slug: str | None = None, is_breaking: bool = False) -> float:
    """
    Compute float priority score. Inputs:
      - base_score: classifier score (0-100)
      - matched_keywords: list of matched strings
      - state, district: detected state/district
      - published_at: datetime
      - category_slug: optional trending category
      - is_breaking: boolean flag

    Weighting (example):
      - base classifier score normalized to 0-100 -> 0-50 weight
      - district match -> +60
      - Hyderabad keyword -> +50
      - Telangana -> +40, Andhra -> +35
      - breaking recent (<1h) -> +20
      - trending category -> +15
      - recency decay: fresher -> small boost up to +10
    """
    score = 0.0

    # classifier base contributes up to 50
    score += (base_score / 100.0) * 50.0

    # district priority
    if district:
        score += 60.0
        if district.lower() == 'hyderabad':
            score += 50.0

    # state boosts
    if state:
        s = state.lower()
        if 'telangana' in s:
            score += 40.0
        elif 'andhra' in s:
            score += 35.0

    # specific keyword boosts
    if any(k.lower() == 'hyderabad' for k in matched_keywords):
        score += 50.0

    # breaking recent
    try:
        if is_breaking and published_at:
            now = datetime.now(timezone.utc)
            delta = (now - published_at).total_seconds()
            if delta <= BREAKING_RECENCY_SECONDS:
                score += 20.0
    except Exception:
        pass

    # trending category heuristics (simple example)
    if category_slug in ('technology', 'sports', 'politics'):
        score += 15.0

    # recency small boost (freshness)
    try:
        now = datetime.now(timezone.utc)
        age_hours = max((now - published_at).total_seconds() / 3600.0, 0.0)
        freshness = max(0.0, 10.0 - min(age_hours, 10.0))  # up to +10 for very fresh
        score += freshness
    except Exception:
        pass

    # clamp
    if score < 0:
        score = 0.0
    return float(score)
