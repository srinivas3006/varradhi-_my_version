from __future__ import annotations

from jsonschema import Draft202012Validator, FormatChecker

from utils.response_utils import unwrap_data, response_json


def validate_response_schema(response, schema: dict) -> None:
    # Determine whether the schema is for the full envelope (has top-level
    # properties like `data`/`errors`) or for the inner `data` object. If
    # schema describes the envelope, validate the full response JSON; else
    # validate the unwrapped `data` object.
    body = response_json(response)
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    if isinstance(body, dict) and ("data" in props or "errors" in props or "meta" in props):
        payload = body
    else:
        payload = unwrap_data(response)

    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda error: error.path)
    assert not errors, "\n".join(
        f"{list(error.path)}: {error.message}" for error in errors
    )
