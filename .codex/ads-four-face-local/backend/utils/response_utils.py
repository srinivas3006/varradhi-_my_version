from __future__ import annotations

from typing import Any

import requests


def response_json(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {}


def unwrap_data(response: requests.Response) -> Any:
    body = response_json(response)
    if isinstance(body, dict) and "data" in body:
        return body["data"]
    return body


def unwrap_errors(response: requests.Response) -> Any:
    body = response_json(response)
    if isinstance(body, dict) and "errors" in body:
        return body["errors"]
    return body


def extract_access_token(response: requests.Response) -> str:
    payload = unwrap_data(response)
    if not isinstance(payload, dict):
        raise AssertionError(f"Login response data must be an object, got {type(payload).__name__}")

    token = payload.get("access")
    if not token:
        raise AssertionError(f"Login response does not contain access token. Payload: {payload}")
    return token
