"""Tests for secret redaction."""

from repo_manager.redact import redact_mapping, redact_text


def test_redact_text_replaces_token() -> None:
    assert redact_text("token=abc12345", ["abc12345"]) == "token=***"


def test_redact_mapping_hides_sensitive_keys() -> None:
    payload = {
        "name": "demo",
        "temp_clone_token": "super-secret-clone-token",
        "owner": {"login": "cloudmentor", "token": "nested-secret"},
    }
    redacted = redact_mapping(payload)
    assert redacted["name"] == "demo"
    assert redacted["temp_clone_token"] == "***"
    assert redacted["owner"]["token"] == "***"
    assert "super-secret-clone-token" not in str(redacted)
