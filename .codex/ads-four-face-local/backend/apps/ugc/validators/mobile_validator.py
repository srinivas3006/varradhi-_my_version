from django.core.exceptions import ValidationError


INDIAN_MOBILE_ERROR = 'Mobile number must contain exactly 10 digits.'


def validate_indian_mobile(mobile: str) -> str:
    value = str(mobile or '')
    if not value.isdigit() or len(value) != 10:
        raise ValidationError(INDIAN_MOBILE_ERROR)
    return value
