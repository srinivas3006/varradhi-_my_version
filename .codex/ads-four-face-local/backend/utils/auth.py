from __future__ import annotations

from copy import deepcopy

from config.api_automation import EnvironmentConfig
from data.test_data import VALID_LOGIN_PAYLOAD
from utils.api_client import APIClient
from utils.response_utils import extract_access_token


class AuthManager:
    def __init__(self, client: APIClient, config: EnvironmentConfig, worker_id: str) -> None:
        self.client = client
        self.config = config
        self.worker_id = worker_id
        self._token: str | None = None

    def login_payload(self) -> dict[str, str]:
        payload = deepcopy(VALID_LOGIN_PAYLOAD)
        payload["device_id"] = f"api-automation-{self.worker_id}"
        return payload

    def token(self) -> str:
        if self._token:
            return self._token

        response = self.client.post(self.config.login_endpoint, json=self.login_payload())
        if response.status_code != 200:
            raise AssertionError(
                f"Login failed while creating auth token. "
                f"Status={response.status_code}, body={response.text}"
            )

        self._token = extract_access_token(response)
        return self._token
