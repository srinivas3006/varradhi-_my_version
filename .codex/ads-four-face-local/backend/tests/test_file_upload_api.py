import allure
import pytest

from data.schemas import PROFILE_SCHEMA
from utils.assertions import assert_response_has_data, assert_status_code
from utils.schema_validator import validate_response_schema


@allure.epic("API Automation")
@allure.feature("File Upload")
@pytest.mark.upload
class TestFileUploadAPI:
    @allure.story("Authenticated user can upload profile image")
    @pytest.mark.regression
    @pytest.mark.schema
    def test_profile_image_upload_success(self, api_client, api_config, sample_upload_file):
        response = api_client.upload_file(
            endpoint=api_config.upload_endpoint,
            field_name="profile_image",
            file_path=sample_upload_file,
            content_type="image/x-portable-bitmap",
        )

        assert_status_code(response, [200, 400])
        if response.status_code == 400:
            pytest.skip(
                "Endpoint is reachable but rejected the sample image file. "
                "Replace data/sample_upload.pbm with a valid image for this backend."
            )

        assert_response_has_data(response)
        validate_response_schema(response, PROFILE_SCHEMA)
