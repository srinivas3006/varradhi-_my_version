from __future__ import annotations

from typing import Any, TypedDict


class ProviderResult(TypedDict, total=False):
    provider: str
    status: str
    items: list[dict[str, Any]]
    error: str | None
    rate_limited: bool
    status_code: int | None
    stats: dict[str, Any]
