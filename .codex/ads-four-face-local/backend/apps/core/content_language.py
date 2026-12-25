def resolve_content_language(request, *, guest_default: str = 'en') -> str:
    language = request.query_params.get('lang', request.query_params.get('language'))
    if language:
        return str(language).strip().lower() or guest_default
    if request.user.is_authenticated:
        preferred = getattr(request.user, 'preferred_language', None)
        if preferred:
            return str(preferred).strip().lower()
    return guest_default
