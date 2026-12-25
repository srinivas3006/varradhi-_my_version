"""
Centralized lightweight location inference helper used by ingestion.
Provides `infer_article_location(title, summary, source_name)` returning
{state, district, location_tags} using keyword mapping.
"""
from typing import Dict, List
import re

# City -> (state, district) mapping (seeded with requested examples)
_CITY_MAP = {
    'hyderabad': ('Telangana', 'Hyderabad'),
    'adilabad': ('Telangana', 'Adilabad'),
    'suryapet': ('Telangana', 'Suryapet'),
    'warangal': ('Telangana', 'Warangal'),
    'nizamabad': ('Telangana', 'Nizamabad'),
    'khammam': ('Telangana', 'Khammam'),
    'karimnagar': ('Telangana', 'Karimnagar'),
    'mancherial': ('Telangana', 'Mancherial'),
    'medak': ('Telangana', 'Medak'),
    'toopran': ('Telangana', 'Medak'),
    'sangareddy': ('Telangana', 'Sangareddy'),
    'cyberabad': ('Telangana', 'Hyderabad'),
    'gandipet': ('Telangana', 'Hyderabad'),
    'sircilla': ('Telangana', 'Rajanna Sircilla'),
    'kumram bheem': ('Telangana', 'Komaram Bheem Asifabad'),
    'komaram bheem': ('Telangana', 'Komaram Bheem Asifabad'),
    'vizag': ('Andhra Pradesh', 'Vizag'),
    'visakhapatnam': ('Andhra Pradesh', 'Vizag'),
    'vijayawada': ('Andhra Pradesh', 'Vijayawada'),
    'guntur': ('Andhra Pradesh', 'Guntur'),
    'nellore': ('Andhra Pradesh', 'Nellore'),
    'tirupati': ('Andhra Pradesh', 'Tirupati'),
    'kurnool': ('Andhra Pradesh', 'Kurnool'),
    'kadapa': ('Andhra Pradesh', 'Kadapa'),
    'rajahmundry': ('Andhra Pradesh', 'Rajahmundry'),
    'kakinada': ('Andhra Pradesh', 'Kakinada'),
    'delhi': ('Delhi', 'Delhi'),
    'mumbai': ('Maharashtra', 'Mumbai'),
    'bombay': ('Maharashtra', 'Mumbai'),
    'bangalore': ('Karnataka', 'Bangalore'),
    'bengaluru': ('Karnataka', 'Bangalore'),
}

# Simple set of state keywords for fallback
_STATE_KEYWORDS = {
    'telangana': 'Telangana',
    'andhra': 'Andhra Pradesh',
    'andhra pradesh': 'Andhra Pradesh',
    'maharashtra': 'Maharashtra',
    'karnataka': 'Karnataka',
    'delhi': 'Delhi',
}

# Telugu-script normalization map (Telugu -> (state, district|None) or state-only)
_TELUGU_MAP = {
    'హైదరాబాద్': ('Telangana', 'Hyderabad'),
    'తెలంగాణ': ('Telangana', None),
    'ఆంధ్రప్రదేశ్': ('Andhra Pradesh', None),
    'ఆంధ్ర': ('Andhra Pradesh', None),
    'కర్ణాటక': ('Karnataka', None),
    'సూర్యపేట': ('Telangana', 'Suryapet'),
    'విజయవాడ': ('Andhra Pradesh', 'Vijayawada'),
    'విజయవాద': ('Andhra Pradesh', 'Vijayawada'),
    'నిజామాబాద్': ('Telangana', 'Nizamabad'),
    'కరీంనగర్': ('Telangana', 'Karimnagar'),
    'ఖమ్మం': ('Telangana', 'Khammam'),
    'మెదక్': ('Telangana', 'Medak'),
    'టూప్రాన్': ('Telangana', 'Medak'),
    'సంగారెడ్డి': ('Telangana', 'Sangareddy'),
    'సైబరాబాద్': ('Telangana', 'Hyderabad'),
    'గండిపేట్': ('Telangana', 'Hyderabad'),
    'సిరిసిల్ల': ('Telangana', 'Rajanna Sircilla'),
    'కుమ్రమ్ భీమ్': ('Telangana', 'Komaram Bheem Asifabad'),
}


def _tokenize(text: str) -> str:
    if not text:
        return ''
    try:
        t = re.sub(r"\s+", ' ', str(text)).lower()
        return t
    except Exception:
        return str(text).lower()


def infer_article_location(title: str | None, summary: str | None, source_name: str | None) -> Dict[str, List[str] | str]:
    """Infer state/district/location_tags from text. Lightweight keyword mapping.

    Returns dict: { 'state': str|None, 'district': str|None, 'location_tags': list[str] }
    """
    hay = ' '.join(filter(None, [title or '', summary or '', source_name or '']))
    hay_l = _tokenize(hay)

    tags = []
    state = None
    district = None

    # First detect exact city matches from map using word-boundary search
    for city_key, (st, dist) in _CITY_MAP.items():
        try:
            if re.search(r"\b" + re.escape(city_key) + r"\b", hay_l):
                state = st
                district = dist
                if dist:
                    tags.append(dist)
                tags.append(st)
                break
        except Exception:
            continue

    # Check Telugu-script keywords (exact substrings) in original hay (not lowercased)
    if not state:
        try:
            for tk, (st, dist) in _TELUGU_MAP.items():
                if tk in (title or '') or tk in (summary or '') or tk in (source_name or ''):
                    state = st
                    district = dist
                    if dist:
                        tags.append(dist)
                    tags.append(st)
                    break
        except Exception:
            pass

    # If no city matched, detect state keywords
    if not state:
        for sk, sval in _STATE_KEYWORDS.items():
            if re.search(r"\b" + re.escape(sk) + r"\b", hay_l):
                state = sval
                tags.append(sval)
                break

    # If tags-like tokens present in the hay but state still missing, try to derive from tokens
    if not state:
        try:
            # common separators in tag lists: commas, pipes, slashes
            tokens = re.split(r'[\,\|/\-]+', hay_l)
            for tok in tokens:
                t = tok.strip()
                if not t:
                    continue
                # check city map tokens
                for city_key, (st, dist) in _CITY_MAP.items():
                    if city_key == t or city_key in t:
                        state = st
                        district = dist
                        if dist:
                            tags.append(dist)
                        tags.append(st)
                        break
                if state:
                    break
        except Exception:
            pass

    # normalize unique tags
    unique_tags = []
    for t in tags:
        if t and t not in unique_tags:
            unique_tags.append(t)

    return {
        'state': state,
        'district': district,
        'location_tags': unique_tags,
    }
