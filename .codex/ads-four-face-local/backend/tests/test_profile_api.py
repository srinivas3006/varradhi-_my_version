import allure
import pytest

from data.schemas import ERROR_ENVELOPE_SCHEMA, PROFILE_SCHEMA
from utils.assertions import assert_error_response, assert_response_has_data, assert_status_code
from utils.data_factory import profile_update_payload
from utils.schema_validator import validate_response_schema


@allure.epic("API Automation")
@allure.feature("Profile")
@pytest.mark.profile
class TestProfileAPI:
    @allure.story("Authenticated user can fetch profile")
    @pytest.mark.smoke
    @pytest.mark.schema
    def test_get_profile_success(self, api_client, api_config):
        response = api_client.get(api_config.profile_endpoint)

        assert_status_code(response, 200)
        assert_response_has_data(response)
        validate_response_schema(response, PROFILE_SCHEMA)

    @allure.story("Authenticated user can update profile")
    @pytest.mark.regression
    def test_update_profile_success(self, api_client, api_config):
        payload = profile_update_payload()

        response = api_client.patch(api_config.profile_endpoint, json=payload)

        assert_status_code(response, 200)
        data = assert_response_has_data(response)
        assert data["full_name"] == payload["full_name"]
        validate_response_schema(response, PROFILE_SCHEMA)

    @allure.story("Profile endpoint rejects missing JWT")
    @pytest.mark.negative
    def test_get_profile_without_token(self, public_client, api_config):
        response = public_client.get(api_config.profile_endpoint)

        assert_status_code(response, 401)
        assert_error_response(response)
        validate_response_schema(response, ERROR_ENVELOPE_SCHEMA)
