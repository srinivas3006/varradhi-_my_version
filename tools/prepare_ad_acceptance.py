"""Prepare defines only from supplied isolation evidence; never builds/deploys."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit


def prepare(evidence):
    origin = evidence.get('api_origin', '')
    url = urlsplit(origin)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path not in ('', '/')
            or url.hostname.lower().rstrip('.') == 'api.vaaradhinews.com'):
        raise ValueError('An approved isolated HTTPS origin is required; production is rejected.')
    if evidence.get('isolation_verified') is not True:
        raise ValueError('Verified reader/inventory isolation is required.')
    for field in ['approved_by', 'isolation_evidence', 'backend_revision', 'migration_evidence']:
        if not isinstance(evidence.get(field), str) or not evidence[field].strip():
            raise ValueError(f'Missing {field}; do not invent approval evidence.')
    if evidence.get('migration') != '0013_four_face_creatives':
        raise ValueError('Four-face migration confirmation is required.')
    if evidence.get('approved_hosts') != ['spotlight_inline', 'search_inline', 'splash_single']:
        raise ValueError('This candidate is scoped to the three implemented four-face hosts.')
    normalized = origin.rstrip('/')
    return {
        'ADS_ACCEPTANCE_BUILD': True,
        'ADS_ACCEPTANCE_API_ORIGIN': normalized,
        'ADS_FOUR_FACE_3D_VERIFIED': True,
        'ADS_FOUR_FACE_3D_ORIGIN': normalized,
        'ADS_HOST_CAPABILITY_V1_VERIFIED': False,
        'ADS_HOST_CAPABILITY_V1_ORIGIN': '',
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    definitions = prepare(json.loads(args.evidence.read_text(encoding='utf-8')))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(definitions, indent=2), encoding='utf-8')
    print('Acceptance defines prepared. No build, activation or deployment performed.')
