from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import requests

from utils.response_utils import response_json, unwrap_data


def assert_status_code(response: requests.Response, expected: int | Iterable[int]) -> None:
    expected_values = {expected} if isinstance(expected, int) else set(expected)
    assert response.status_code in expected_values, (
        f"Expected status {sorted(expected_values)}, got {response.status_code}. "
        f"Body: {response.text}"
    )


def assert_json_has_keys(payload: dict[str, Any], expected_keys: Iterable[str]) -> None:
    missing = [key for key in expected_keys if key not in payload]
    assert not missing, f"Missing keys {missing}. Payload: {payload}"


def assert_response_has_data(response: requests.Response) -> Any:
    body = response_json(response)
    assert body, f"Expected JSON response body, got: {response.text}"
    data = unwrap_data(response)
    assert data is not None, f"Expected response data, got: {body}"
    return data


def assert_error_response(response: requests.Response) -> None:
    body = response_json(response)
    assert body, f"Expected JSON error body, got: {response.text}"
    if isinstance(body, dict) and "errors" in body:
        assert body["errors"] is not None, f"Expected errors object, got: {body}"
