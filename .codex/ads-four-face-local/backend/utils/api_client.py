from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from apps.articles.http_client import build_session

try:
    import allure
except ImportError:  # pragma: no cover - useful if someone runs without allure installed
    allure = None

from config.api_automation import EnvironmentConfig
from utils.logger import get_logger


class APIClient:
    def __init__(self, config: EnvironmentConfig) -> None:
        self.config = config
        # Use a session configured with the project's standard retry policy
        # but keep it instance-local so headers do not leak between tests.
        self.session = build_session()
        self.logger = get_logger(self.__class__.__name__)

        # Instance session already has retry adapters mounted by build_session()
        self.session.headers.update(config.default_headers)

    def set_bearer_token(self, token: str) -> None:
        self.session.headers.update({"Authorization": f"Bearer {token}"})

    def clear_auth(self) -> None:
        self.session.headers.pop("Authorization", None)

    def get(self, endpoint: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", endpoint, **kwargs)

    def post(self, endpoint: str, **kwargs: Any) -> requests.Response:
        return self.request("POST", endpoint, **kwargs)

    def patch(self, endpoint: str, **kwargs: Any) -> requests.Response:
        return self.request("PATCH", endpoint, **kwargs)

    def put(self, endpoint: str, **kwargs: Any) -> requests.Response:
        return self.request("PUT", endpoint, **kwargs)

    def delete(self, endpoint: str, **kwargs: Any) -> requests.Response:
        return self.request("DELETE", endpoint, **kwargs)

    def upload_file(
        self,
        endpoint: str,
        field_name: str,
        file_path: str | Path,
        method: str = "PATCH",
        data: dict[str, Any] | None = None,
        content_type: str = "application/octet-stream",
        **kwargs: Any,
    ) -> requests.Response:
        path = Path(file_path)
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("Accept", "application/json")

        with path.open("rb") as file_obj:
            files = {field_name: (path.name, file_obj, content_type)}
            return self.request(
                method,
                endpoint,
                data=data,
                files=files,
                headers=headers,
                **kwargs,
            )

    def request(self, method: str, endpoint: str, **kwargs: Any) -> requests.Response:
        url = urljoin(self.config.base_url, endpoint)
        kwargs.setdefault("timeout", self.config.timeout_seconds)

        if kwargs.get("files"):
            headers = dict(kwargs.pop("headers", {}) or {})
            headers.setdefault("Accept", "application/json")
            kwargs["headers"] = headers

        self._log_request(method, url, kwargs)
        response = self.session.request(method, url, **kwargs)
        self._log_response(response)
        return response

    def _log_request(self, method: str, url: str, kwargs: dict[str, Any]) -> None:
        safe_kwargs = {key: value for key, value in kwargs.items() if key != "files"}
        self.logger.info("REQUEST %s %s %s", method.upper(), url, self._to_json(safe_kwargs))
        self._attach("request", {"method": method.upper(), "url": url, "kwargs": safe_kwargs})

    def _log_response(self, response: requests.Response) -> None:
        body = response.text[:5000]
        self.logger.info(
            "RESPONSE %s %s %s",
            response.status_code,
            response.url,
            body,
        )
        self._attach(
            "response",
            {
                "status_code": response.status_code,
                "url": response.url,
                "headers": dict(response.headers),
                "body": body,
            },
        )

    def _attach(self, name: str, payload: Any) -> None:
        if allure is None:
            return
        allure.attach(
            self._to_json(payload),
            name=name,
            attachment_type=allure.attachment_type.JSON,
        )

    @staticmethod
    def _to_json(payload: Any) -> str:
        try:
            return json.dumps(payload, indent=2, default=str)
        except TypeError:
            return str(payload)
