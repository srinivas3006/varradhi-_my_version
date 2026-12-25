from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover - dependency is listed in requirements.txt
    yaml = None

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dependency is listed in requirements.txt
    load_dotenv = None


ROOT_DIR = Path(__file__).resolve().parents[1]
if load_dotenv:
    load_dotenv(ROOT_DIR / ".env.api")

DEFAULT_ENVIRONMENTS: dict[str, dict[str, Any]] = {
    "dev": {
        "base_url": "http://127.0.0.1:8000/api/v1/",
        "login_endpoint": "auth/login/",
        "profile_endpoint": "auth/me/",
        "upload_endpoint": "auth/me/",
        "timeout_seconds": 30,
        "retry_total": 3,
        "retry_backoff_factor": 0.5,
        "default_headers": {
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    },
    "staging": {
        "base_url": "https://staging.example.com/api/v1/",
        "login_endpoint": "auth/login/",
        "profile_endpoint": "auth/me/",
        "upload_endpoint": "auth/me/",
        "timeout_seconds": 30,
        "retry_total": 3,
        "retry_backoff_factor": 0.5,
        "default_headers": {
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    },
    "prod": {
        "base_url": "https://api.example.com/api/v1/",
        "login_endpoint": "auth/login/",
        "profile_endpoint": "auth/me/",
        "upload_endpoint": "auth/me/",
        "timeout_seconds": 30,
        "retry_total": 3,
        "retry_backoff_factor": 0.5,
        "default_headers": {
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    },
}


@dataclass(frozen=True)
class EnvironmentConfig:
    name: str
    base_url: str
    login_endpoint: str
    profile_endpoint: str
    upload_endpoint: str
    default_headers: dict[str, str] = field(default_factory=dict)
    timeout_seconds: int = 30
    retry_total: int = 3
    retry_backoff_factor: float = 0.5
    retry_status_codes: tuple[int, ...] = (429, 500, 502, 503, 504)


def _read_environment_file() -> dict[str, Any]:
    if yaml is None:
        return DEFAULT_ENVIRONMENTS

    path = ROOT_DIR / "config" / "environments.yml"
    if not path.exists():
        return DEFAULT_ENVIRONMENTS

    with path.open("r", encoding="utf-8") as file:
        return yaml.safe_load(file)


def get_config() -> EnvironmentConfig:
    environments = _read_environment_file()
    env_name = os.getenv("API_ENV", "dev").lower()
    if env_name not in environments:
        supported = ", ".join(sorted(environments))
        raise ValueError(f"Unsupported API_ENV '{env_name}'. Supported values: {supported}")

    raw = environments[env_name]
    base_url = os.getenv("API_BASE_URL", raw["base_url"]).rstrip("/") + "/"

    return EnvironmentConfig(
        name=env_name,
        base_url=base_url,
        login_endpoint=os.getenv("API_LOGIN_ENDPOINT", raw["login_endpoint"]),
        profile_endpoint=os.getenv("API_PROFILE_ENDPOINT", raw["profile_endpoint"]),
        upload_endpoint=os.getenv("API_UPLOAD_ENDPOINT", raw["upload_endpoint"]),
        default_headers=raw.get("default_headers", {}),
        timeout_seconds=int(os.getenv("API_TIMEOUT_SECONDS", raw.get("timeout_seconds", 30))),
        retry_total=int(os.getenv("API_RETRY_TOTAL", raw.get("retry_total", 3))),
        retry_backoff_factor=float(
            os.getenv("API_RETRY_BACKOFF_FACTOR", raw.get("retry_backoff_factor", 0.5))
        ),
    )
