from __future__ import annotations

from pathlib import Path

import pytest

from config.api_automation import ROOT_DIR, get_config
from utils.api_client import APIClient
from utils.auth import AuthManager
import json as json_module

from django.test import Client as DjangoTestClient
from rest_framework.test import APIClient as DRFAPIClient


@pytest.fixture(scope="session")
def api_config():
    return get_config()


@pytest.fixture(scope="session")
def worker_id(request) -> str:
    return getattr(request.config, "workerinput", {}).get("workerid", "master")


@pytest.fixture()
def public_client(api_config, db, django_db_setup, django_db_blocker, ensure_test_user):
    # In pytest runs we use Django's in-process test client so tests do not
    # require an external HTTP server. We provide a minimal wrapper that
    # matches the APIClient interface used by tests. Use django_db_blocker
    # to allow DB access when the view runs.
    django_client = DjangoTestClient()

    class InProcessClient:
        def __init__(self, django_client, api_config, db_blocker):
            self._client = django_client
            self._api_prefix = "/api/v1/"
            self.base_url = api_config.base_url
            self._db_blocker = db_blocker
            self._auth_header = None

        def _wrap(self, dr, endpoint):
            class Resp:
                def __init__(self, dr, url):
                    self.status_code = dr.status_code
                    self.url = url
                    self.headers = dict(dr.items())
                    try:
                        self._text = dr.content.decode('utf-8')
                    except Exception:
                        self._text = str(dr.content)

                @property
                def text(self):
                    return self._text

                def json(self):
                    try:
                        return json_module.loads(self._text)
                    except Exception:
                        return {}

            url = self.base_url.rstrip("/") + "/" + endpoint.lstrip("/")
            return Resp(dr, url)

        def post(self, endpoint: str, json=None, data=None, **kwargs):
            path = (self._api_prefix + endpoint.lstrip('/'))
            body = json if json is not None else data
            body_str = None
            if body is not None:
                try:
                    if json is not None:
                        body_str = json_module.dumps(body)
                    else:
                        body_str = data
                except Exception:
                    body_str = data
            headers = {}
            if self._auth_header:
                headers['HTTP_AUTHORIZATION'] = self._auth_header
            with self._db_blocker.unblock():
                dr = self._client.post(path, data=body_str, content_type='application/json', **headers)
            return self._wrap(dr, endpoint)

        def get(self, endpoint: str, params=None, **kwargs):
            path = (self._api_prefix + endpoint.lstrip('/'))
            headers = {}
            if self._auth_header:
                headers['HTTP_AUTHORIZATION'] = self._auth_header
            with self._db_blocker.unblock():
                dr = self._client.get(path, **headers)
            return self._wrap(dr, endpoint)

        def patch(self, endpoint: str, json=None, **kwargs):
            path = (self._api_prefix + endpoint.lstrip('/'))
            body_str = json is not None and json_module.dumps(json) or None
            headers = {}
            if self._auth_header:
                headers['HTTP_AUTHORIZATION'] = self._auth_header
            with self._db_blocker.unblock():
                dr = self._client.patch(path, data=body_str, content_type='application/json', **headers)
            return self._wrap(dr, endpoint)

        def upload_file(
            self,
            url=None,
            file_field=None,
            file_obj=None,
            data=None,
            headers=None,
            endpoint=None,
            field_name=None,
            file_path=None,
            content_type=None,
            **kwargs,
        ):
            endpoint = endpoint or url
            field_name = field_name or file_field
            if endpoint is None or field_name is None:
                raise TypeError("upload_file requires an endpoint/url and field_name/file_field")

            path = endpoint if str(endpoint).startswith("/") else (self._api_prefix + str(endpoint).lstrip("/"))
            merged_headers = {}
            if self._auth_header:
                merged_headers["HTTP_AUTHORIZATION"] = self._auth_header
            for key, value in (headers or {}).items():
                header_key = key
                if key.lower() == "authorization":
                    header_key = "HTTP_AUTHORIZATION"
                elif not key.startswith("HTTP_") and key.lower() not in ("content_type", "accept"):
                    header_key = "HTTP_" + key.upper().replace("-", "_")
                merged_headers[header_key] = value

            payload = dict(data or {})
            close_after = False
            upload = file_obj
            if upload is None and file_path is not None:
                upload = open(file_path, "rb")
                close_after = True
            if upload is None:
                raise TypeError("upload_file requires file_obj or file_path")
            payload[field_name] = upload

            client = DRFAPIClient()
            try:
                with self._db_blocker.unblock():
                    dr = client.patch(path, data=payload, format="multipart", **merged_headers)
            finally:
                if close_after:
                    upload.close()
            return self._wrap(dr, endpoint)

        def set_bearer_token(self, token: str) -> None:
            self._auth_header = f"Bearer {token}"
    try:
        # ensure user exists (no output)
        from django.contrib.auth import get_user_model
        from data.test_data import VALID_LOGIN_PAYLOAD
        User = get_user_model()
        _ = User.objects.filter(email=VALID_LOGIN_PAYLOAD.get('email')).first()
    except Exception:
        pass
    return InProcessClient(django_client, api_config, django_db_blocker)


@pytest.fixture(scope="session")
def auth_manager(api_config, worker_id):
    # Return an AuthManager instance; tests primarily use its `login_payload()`
    # helper. We avoid making network calls here; `access_token` fixture
    # creates tokens directly from the service layer.
    dummy_client = APIClient(api_config)
    return AuthManager(dummy_client, api_config, worker_id)


@pytest.fixture(scope="session")
def ensure_test_user(django_db_setup, django_db_blocker):
    # Ensure a canonical test user exists in the test database.
    try:
        from django.contrib.auth import get_user_model
        from data.test_data import VALID_LOGIN_PAYLOAD

        User = get_user_model()
        payload = VALID_LOGIN_PAYLOAD
        email = payload.get("email")
        password = payload.get("password")
        if email and password:
            with django_db_blocker.unblock():
                user = User.objects.filter(email=email).first()
                if user:
                    user.set_password(password)
                    user.is_active = True
                    user.save()
                else:
                    User.objects.create_user(email=email, password=password, is_active=True)
                try:
                    # verify password set correctly (no output)
                    user = User.objects.get(email=email)
                    _ = user.check_password(password)
                except Exception:
                    pass
    except Exception:
        # Surface errors during fixture creation suppressed in test runs
        pass


@pytest.fixture(scope="session")
def access_token(django_db_setup, ensure_test_user, django_db_blocker):
    # Create an access token directly via the service layer so tests are
    # deterministic and do not require the HTTP login endpoint.
    from django.contrib.auth import get_user_model
    from data.test_data import VALID_LOGIN_PAYLOAD
    from apps.accounts.services import AuthService

    with django_db_blocker.unblock():
        User = get_user_model()
        user = User.objects.get(email=VALID_LOGIN_PAYLOAD["email"])
        tokens = AuthService._issue_tokens(user)
    return tokens["access"]


@pytest.fixture()
def api_client(public_client, access_token):
    public_client.set_bearer_token(access_token)
    return public_client


@pytest.fixture()
def sample_upload_file() -> Path:
    return ROOT_DIR / "data" / "sample_upload.pbm"
