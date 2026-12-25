"""OpenAPI schema filtering helpers."""

from __future__ import annotations


LEGACY_ADMIN_DOC_PREFIXES = (
    '/api/v1/categories/admin/',
    '/api/v1/ads/admin/',
    '/api/v1/posters/admin/',
    '/api/v1/polls/admin/',
    '/api/v1/notifications/admin/',
    '/api/v1/ugc/admin/',
    '/api/v1/rewards/admin/',
)


def hide_legacy_admin_endpoints(endpoints):
    """Hide legacy admin aliases from Swagger while keeping runtime routes alive."""
    filtered = []
    for path, path_regex, method, callback in endpoints:
        if any(path.startswith(prefix) for prefix in LEGACY_ADMIN_DOC_PREFIXES):
            continue
        filtered.append((path, path_regex, method, callback))
    return filtered
