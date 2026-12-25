#!/usr/bin/env python

import os
import sys
from pathlib import Path



def _cli_settings_module(argv):
    """Return settings module from --settings CLI option, if present."""
    for index, arg in enumerate(argv):
        if arg.startswith('--settings='):
            return arg.split('=', 1)[1]
        if arg == '--settings' and index + 1 < len(argv):
            return argv[index + 1]
    return None


def load_local_env():
    """Load .env before selecting Django settings when running locally."""
    from config.env_loader import load_env_before_settings

    load_env_before_settings(Path(__file__).resolve().parent)


def main():
    """Run administrative tasks."""

    cli_settings = _cli_settings_module(sys.argv)
    if cli_settings:
        os.environ['DJANGO_SETTINGS_MODULE'] = cli_settings

    load_local_env()

    os.environ.setdefault(
        'DJANGO_SETTINGS_MODULE',
        os.getenv('DJANGO_SETTINGS_MODULE', 'config.settings.dev')
    )

    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and available "
            "on your PYTHONPATH environment variable? Did you forget to activate "
            "a virtual environment?"
        ) from exc

    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()

