"""
Lightweight, production-ready location classifier for AP/Telangana.
Returns structured classification for an article using title/summary/content.
"""
from __future__ import annotations

import re
from typing import Dict, List

DISTRICTS = [
    'Hyderabad', 'Warangal', 'Karimnagar', 'Nizamabad', 'Khammam',
    'Vizag', 'Visakhapatnam', 'Vijayawada', 'Guntur', 'Nellore',
    'Tirupati', 'Kurnool', 'Kadapa', 'Rajahmundry', 'Kakinada'
]
STATES = ['Telangana', 'Andhra Pradesh', 'Andhra']

# Basic Telugu transliterations / common variations (not exhaustive)
TELUGU_KEYWORDS = [
    'తెలంగాణ', 'ఆంధ్రప్రదేశ్', 'ఆంధ్ర', 'హైదరాబాద్', 'వ‌రంగల్', 'విశాఖ',
]

# Precompute lowercase sets for fast matching
_DISTRICTS_LOWER = [d.lower() for d in DISTRICTS]
_STATES_LOWER = [s.lower() for s in STATES]
_TELUGU_LOWER = [t.lower() for t in TELUGU_KEYWORDS]


def _tokenize(text: str) -> str:
    if not text:
        return ''
    try:
        # Normalize whitespace and lowercase
        return re.sub(r"\s+", ' ', str(text)).lower()
    except Exception:
        return str(text).lower()


def classify_text(title: str | None, summary: str | None, content: str | None) -> Dict:
    """
    Classify an article by location. Returns dict with keys:
    - state: str|None
    - district: str|None
    - is_regional: bool
    - score: int (0-100)
    - matched_keywords: list[str]
    """
    hay = ' '.join(filter(None, [title or '', summary or '', content or '']))
    hay_l = _tokenize(hay)

    matched: List[str] = []
    state = None
    district = None
    score = 0

    # District exact matches first (highest priority)
    for d, dl in zip(DISTRICTS, _DISTRICTS_LOWER):
        if dl in hay_l:
            matched.append(d)
            district = d
            score += 60
            # add state inference for AP/Telangana ambiguous districts (Vizag => Andhra)
            break

    # State detection
    for s, sl in zip(STATES, _STATES_LOWER):
        if sl in hay_l:
            matched.append(s)
            state = s if s != 'Andhra' else 'Andhra Pradesh'
            if s == 'Telangana':
                score += 40
            else:
                score += 35
            break

    # Telugu keywords
    for index, tk in enumerate(_TELUGU_LOWER):
        if tk in hay_l and tk not in matched:
            matched.append(tk)
            if index == 0 and not state:
                state = 'Telangana'
                score += 30
            elif index in {1, 2} and not state:
                state = 'Andhra Pradesh'
                score += 25
            # small boost for local language presence
            score += 10

    # If district found but state not inferred, try to map known districts to states
    if district and not state:
        d_low = district.lower()
        # heuristics: Vizag/Visakhapatnam/Guntur/Nellore/Tirupati/Kurnool/Kadapa/Rajahmundry/Kakinada => Andhra
        andhra_like = {'vizag', 'visakhapatnam', 'vijayawada', 'guntur', 'nellore', 'tirupati', 'kurnool', 'kadapa', 'rajahmundry', 'kakinada'}
        if d_low in andhra_like:
            state = 'Andhra Pradesh'
            score += 10
        else:
            # default to Telangana for other listed districts
            state = 'Telangana'
            score += 10

    is_regional = bool(state or district or matched)

    # Normalize score to 0-100 range defensively
    score = min(max(int(score), 0), 100)

    return {
        'state': state,
        'district': district,
        'is_regional': is_regional,
        'score': score,
        'matched_keywords': matched,
    }


if __name__ == '__main__':
    # quick manual test
    print(classify_text('Hyderabad man wins award', 'Local event in Hyderabad', 'Details'))
