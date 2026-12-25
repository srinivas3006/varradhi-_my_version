import allure
import pytest

from data.schemas import ERROR_ENVELOPE_SCHEMA, LOGIN_SUCCESS_SCHEMA
from data.test_data import INVALID_LOGIN_CASES
from utils.assertions import assert_error_response, assert_json_has_keys, assert_status_code
from utils.response_utils import unwrap_data
from utils.schema_validator import validate_response_schema


@allure.epic("API Automation")
@allure.feature("Authentication")
@pytest.mark.auth
class TestLoginAPI:
    @allure.story("User can log in with valid credentials")
    @pytest.mark.smoke
    @pytest.mark.schema
    def test_login_success(self, public_client, api_config, auth_manager):
        response = public_client.post(api_config.login_endpoint, json=auth_manager.login_payload())

        assert_status_code(response, 200)
        data = unwrap_data(response)
        assert_json_has_keys(data, ["access"])
        validate_response_schema(response, LOGIN_SUCCESS_SCHEMA)

    @allure.story("Invalid login requests are rejected")
    @pytest.mark.negative
    @pytest.mark.parametrize("case_name,payload,expected_status", INVALID_LOGIN_CASES)
    def test_login_negative_cases(
        self,
        public_client,
        api_config,
        auth_manager,
        case_name,
        payload,
        expected_status,
    ):
        full_payload = auth_manager.login_payload()
        full_payload.update(payload)

        response = public_client.post(api_config.login_endpoint, json=full_payload)

        assert_status_code(response, expected_status)
        assert_error_response(response)
        validate_response_schema(response, ERROR_ENVELOPE_SCHEMA)
