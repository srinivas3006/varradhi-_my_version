from ipaddress import ip_address

from django.conf import settings


def _normalized_ip(value: str) -> str:
    candidate = str(value or '').strip()
    if not candidate:
        return ''
    try:
        return str(ip_address(candidate))
    except ValueError:
        return ''


def get_client_ip(request) -> str:
    """Return the client IP without trusting user-supplied forwarding entries."""
    trusted_proxy_hops = max(0, int(getattr(settings, 'TRUSTED_PROXY_HOPS', 1)))
    forwarded_chain = [
        normalized
        for value in request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')
        if (normalized := _normalized_ip(value))
    ]

    if trusted_proxy_hops and len(forwarded_chain) >= trusted_proxy_hops:
        return forwarded_chain[-trusted_proxy_hops]

    return _normalized_ip(request.META.get('REMOTE_ADDR', ''))
