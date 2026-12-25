"""
ASGI config for config project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/asgi/
"""

import os
from pathlib import Path

from config.env_loader import load_env_before_settings


def load_local_env():
    """Load .env before selecting Django settings when running locally."""
    load_env_before_settings(Path(__file__).resolve().parent.parent)


load_local_env()

# Initialize OpenTelemetry as early as possible
try:
    from . import otel  # noqa: F401
except Exception:
    pass

from django.core.asgi import get_asgi_application

os.environ.setdefault(
    'DJANGO_SETTINGS_MODULE',
    os.getenv('DJANGO_SETTINGS_MODULE', 'config.settings.dev')
)

application = get_asgi_application()
