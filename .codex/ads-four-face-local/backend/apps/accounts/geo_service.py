"""apps.accounts.geo_service

Lightweight Nominatim wrapper with deterministic normalization, raw payload
preservation, candidate extraction + scoring and zoom-based retries.

reverse_geocode(lat, lon) returns a dictionary with compatibility keys used
by the codebase (village, city, subdistrict, district, state, country) plus
additional debug fields: `raw_address`, `candidates`, `location_provider`,
`location_confidence`.

Behavior notes:
- Preserves the raw provider payload in `raw_address`.
- Extracts multiple candidate names from address parts (village, hamlet,
  town, city, municipality, county, state_district, district, state).
- Scores candidates by administrative type and provider importance score.
- Retries reverse lookups with decreasing zoom (18,16,14) and picks the
  highest-confidence candidate set.
- Safe: if geopy/Nominatim is not available we return the compatibility keys
  with None values; no hardcoded village lists or production-breaking changes.
"""

import logging
import json
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)


def _safe_import_geopy():
    try:
        from geopy import Nominatim

        return Nominatim
    except Exception:
        return None


def _normalize_name(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    import re

    SUFFIX_RE = re.compile(r"\b(?:district|mandal|taluk|taluka|tehsil)\b", flags=re.I)
    v = str(val).strip()
    v = SUFFIX_RE.sub("", v)
    v = v.split(",")[0].strip()
    v = re.sub(r"\s+", " ", v).strip()
    return v or None


_TYPE_WEIGHTS = {
    'village': 1000,
    'hamlet': 900,
    'suburb': 800,
    'town': 850,
    'city': 800,
    'municipality': 750,
    'county': 600,
    'state_district': 600,
    'district': 600,
    'state': 300,
    'country': 100,
}


def _collect_candidates(addr: Dict[str, Any]) -> List[Dict[str, Any]]:
    # fields we consider as candidate sources; preserve original key as 'type'
    keys = [
        'village', 'hamlet', 'suburb', 'town', 'city', 'municipality',
        'county', 'state_district', 'district', 'state', 'country'
    ]
    candidates = []
    for k in keys:
        raw = addr.get(k)
        norm = _normalize_name(raw)
        if norm:
            candidates.append({'name': norm, 'type': k, 'raw': raw})
    return candidates


def _score_candidates(candidates: List[Dict[str, Any]], raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    # provider can include 'importance' (float) which we use to nudge scores
    importance = raw.get('importance') or 0.0
    scored = []
    for c in candidates:
        base = _TYPE_WEIGHTS.get(c['type'], 100)
        # boost by importance (scaled)
        score = base + int(float(importance) * 250)
        scored.append({**c, 'score': score})
    scored.sort(key=lambda x: x['score'], reverse=True)
    return scored


def reverse_geocode(lat: float, lon: float, timeout: int = 3) -> Optional[Dict[str, Any]]:
    """Reverse geocode with retries and return rich normalized result.

    Returns a dict containing compatibility keys plus extra debug info.
    """
    Nominatim = _safe_import_geopy()
    if Nominatim is None:
        logger.info('geopy not available; reverse_geocode skipped')
        return {
            'village': None,
            'city': None,
            'subdistrict': None,
            'district': None,
            'state': None,
            'country': None,
            'raw_address': None,
            'candidates': [],
            'location_provider': None,
            'location_confidence': 0.0,
        }

    try:
        geolocator = Nominatim(user_agent='incite-backend', timeout=timeout)

        # try increasingly coarse zooms; prefer highest-confidence result
        best_result: Optional[Dict[str, Any]] = None
        best_top_score = -1

        for zoom in (18, 16, 14):
            try:
                loc = geolocator.reverse((lat, lon), language='en', addressdetails=True, zoom=zoom)
            except TypeError:
                # some geopy versions don't accept zoom as kwarg; try without
                loc = geolocator.reverse((lat, lon), language='en', addressdetails=True)

            if not loc:
                continue

            raw = loc.raw if hasattr(loc, 'raw') else {}
            addr = raw.get('address', {}) if isinstance(raw, dict) else {}

            candidates = _collect_candidates(addr)
            scored = _score_candidates(candidates, raw)

            top_score = scored[0]['score'] if scored else 0

            if top_score > best_top_score:
                best_top_score = top_score
                best_result = {
                    'raw': raw,
                    'addr': addr,
                    'scored': scored,
                    'zoom': zoom,
                }

            # small optimization: if we already have a very high score, stop
            if best_top_score >= 1500:
                break

        if not best_result:
            return {
                'village': None,
                'city': None,
                'subdistrict': None,
                'district': None,
                'state': None,
                'country': None,
                'raw_address': None,
                'candidates': [],
                'location_provider': 'nominatim',
                'location_confidence': 0.0,
            }

        raw = best_result['raw']
        addr = best_result['addr']
        scored = best_result['scored']

        # build compatibility fields: pick top candidate types if present
        # prefer village/hamlet/suburb for `village`, then town/city
        village = None
        city = None
        subdistrict = None
        district = None
        state = None
        country = None

        for item in scored:
            t = item['type']
            n = item['name']
            if not village and t in ('village', 'hamlet', 'suburb'):
                village = n
            if not city and t in ('town', 'city', 'municipality'):
                city = n
            if not subdistrict and t in ('suburb', 'municipality', 'county', 'state_district'):
                subdistrict = n
            if not district and t in ('state_district', 'district', 'county'):
                district = n
            if not state and t == 'state':
                state = n
            if not country and t == 'country':
                country = n

        # fill from raw address if missing
        if not village:
            village = _normalize_name(addr.get('village') or addr.get('hamlet') or addr.get('suburb'))
        if not city:
            city = _normalize_name(addr.get('city') or addr.get('town') or addr.get('municipality'))
        if not state:
            state = _normalize_name(addr.get('state') or addr.get('province'))
        if not country:
            country = _normalize_name(addr.get('country'))

        # Strict district precedence (avoid district being same as subdistrict):
        raw_state_district = addr.get('state_district')
        raw_county = addr.get('county')

        sd = _normalize_name(raw_state_district)
        d_raw = _normalize_name(addr.get('district'))
        cn = _normalize_name(raw_county)

        # 1. state_district
        # 2. district
        # 3. county only if county != subdistrict and state_district missing
        if sd:
            district = sd
        elif d_raw:
            district = d_raw
        elif cn and (not subdistrict or cn.lower() != (subdistrict or '').lower()):
            district = cn

        # safety: never let district equal subdistrict; if they match and we have
        # state_district, prefer state_district; otherwise clear district
        if district and subdistrict and district.lower() == subdistrict.lower():
            if sd:
                district = sd
            else:
                district = None

        # debug log for normalization result
        try:
            logger.info('GEO_NORMALIZATION_RESULT %s', json.dumps({
                'raw_state_district': raw_state_district,
                'raw_county': raw_county,
                'village': village,
                'subdistrict': subdistrict,
                'district': district,
            }, ensure_ascii=False))
        except Exception:
            logger.info('GEO_NORMALIZATION_RESULT %s', {
                'raw_state_district': raw_state_district,
                'raw_county': raw_county,
                'village': village,
                'subdistrict': subdistrict,
                'district': district,
            })

        # confidence: normalize best_top_score into 0..1 using a heuristic
        confidence = min(1.0, float(best_top_score) / 2000.0) if best_top_score > 0 else 0.0

        # prepare candidate payload for consumption and debugging
        candidates_out = [{'name': c['name'], 'type': c['type'], 'score': c['score']} for c in scored]

        return {
            'village': village,
            'city': city,
            'subdistrict': subdistrict,
            'district': district,
            'state': state,
            'country': country,
            'raw_address': raw,
            'candidates': candidates_out,
            'location_provider': 'nominatim',
            'location_confidence': confidence,
        }
    except Exception as e:
        logger.exception('reverse_geocode failed: %s', e)
        return {
            'village': None,
            'city': None,
            'subdistrict': None,
            'district': None,
            'state': None,
            'country': None,
            'raw_address': None,
            'candidates': [],
            'location_provider': 'nominatim',
            'location_confidence': 0.0,
        }
