def public_uploader_display_name(user) -> str:
    """Return a public-safe uploader name without exposing full email addresses."""
    if not user:
        return ''
    full_name = (getattr(user, 'full_name', '') or '').strip()
    if full_name:
        return full_name
    email = (getattr(user, 'email', '') or '').strip()
    if '@' in email:
        return email.split('@', 1)[0]
    return email


def public_uploader_avatar_url(user):
    """Return the uploader profile photo URL, or null when unavailable."""
    profile_image = getattr(user, 'profile_image', None)
    if not profile_image:
        return None
    try:
        return profile_image.url
    except Exception:
        return None
