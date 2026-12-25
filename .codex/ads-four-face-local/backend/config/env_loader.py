from __future__ import annotations

import os
from pathlib import Path


def _read_env_value(env_path: Path, key: str) -> str:
    try:
        lines = env_path.read_text(encoding='utf-8-sig').splitlines()
    except OSError:
        return ''

    prefix = f'{key}='
    for line in lines:
        value = line.strip()
        if not value or value.startswith('#') or not value.startswith(prefix):
            continue
        raw = value.split('=', 1)[1].strip()
        return raw.strip('"').strip("'")
    return ''


def load_env_before_settings(base_dir: str | Path) -> None:
    """Load local .env early enough for Django settings module selection.

    Real environment variables and explicit CLI ``--settings`` must win over
    local ``.env`` values. This keeps local convenience from silently forcing
    dev settings during production checks or deploy commands.
    """
    env_path = Path(base_dir) / '.env'
    if not env_path.exists():
        return

    try:
        import environ
        environ.Env.read_env(str(env_path), overwrite=False)
    except Exception:
        pass

    settings_module = _read_env_value(env_path, 'DJANGO_SETTINGS_MODULE')
    if settings_module and not os.environ.get('DJANGO_SETTINGS_MODULE'):
        os.environ['DJANGO_SETTINGS_MODULE'] = settings_module
