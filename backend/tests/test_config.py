"""Tests for application settings parsing."""

import re

import pytest
from pydantic import ValidationError

from config import BACKEND_DIR, Settings

ENV_EXAMPLE = BACKEND_DIR.parent / ".env.example"


def _settings(**env) -> Settings:
    # _env_file=None keeps a developer's backend/.env out of these tests.
    return Settings(_env_file=None, **env)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://a.example.com,https://b.example.com", ["https://a.example.com", "https://b.example.com"]),
        (" https://a.example.com/ , http://localhost:5173 ", ["https://a.example.com", "http://localhost:5173"]),
        ('["https://a.example.com", "http://localhost:5173"]', ["https://a.example.com", "http://localhost:5173"]),
        ("https://only.example.com", ["https://only.example.com"]),
        ("", []),
    ],
)
def test_allowed_origins_accepts_csv_and_json(monkeypatch, raw, expected):
    monkeypatch.setenv("ALLOWED_ORIGINS", raw)
    assert _settings().ALLOWED_ORIGINS == expected


def test_allowed_origins_rejects_malformed_json(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", '["https://a.example.com",')
    with pytest.raises(ValidationError):
        _settings()


def test_allowed_origins_default_includes_production_frontend(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    assert "https://intelliclaim-ai.vercel.app" in _settings().ALLOWED_ORIGINS


def test_blank_api_keys_count_as_unset(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "   ")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    settings = _settings()
    assert settings.GROQ_API_KEY is None
    assert settings.has_groq_key is False
    assert settings.has_openai_key is False


KEY_A = "key-aaaaaaaaaaaaaaaa"
KEY_B = "key-bbbbbbbbbbbbbbbb"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", []),
        ("  ", []),
        (KEY_A, [KEY_A]),
        (f" {KEY_A} , {KEY_B},", [KEY_A, KEY_B]),
        (f'["{KEY_A}", "{KEY_B}"]', [KEY_A, KEY_B]),
        (f"{KEY_A},{KEY_A}", [KEY_A]),
    ],
)
def test_api_keys_accepts_csv_and_json(monkeypatch, raw, expected):
    monkeypatch.setenv("API_KEYS", raw)
    settings = _settings()
    assert [key.get_secret_value() for key in settings.API_KEYS] == expected
    assert settings.api_keys_enabled is bool(expected)


@pytest.mark.parametrize(
    "raw",
    [
        "too-short-key",
        "a key with spaces in it",
        "k\u00e9y-aaaaaaaaaaaaaaaa",
        f"{KEY_A},tab\there-aaaaaaaaaaaa",
        f'["{KEY_A}"',
    ],
)
def test_api_keys_rejects_weak_or_unsendable_keys_without_echoing_them(monkeypatch, raw):
    monkeypatch.setenv("API_KEYS", raw)
    with pytest.raises(ValidationError) as error:
        _settings()
    message = str(error.value)
    assert "API_KEYS" in message
    for key in raw.strip('[]"').split(","):
        assert key not in message


def test_api_keys_are_masked_in_the_settings_repr(monkeypatch):
    monkeypatch.setenv("API_KEYS", KEY_A)
    assert KEY_A not in repr(_settings())


def test_settings_errors_never_echo_the_value(monkeypatch):
    """Settings hold secrets, so pydantic is told not to print the rejected input."""
    monkeypatch.setenv("LLM_MAX_RETRIES", "s3cr3t-value")
    with pytest.raises(ValidationError) as error:
        _settings()
    assert "LLM_MAX_RETRIES" in str(error.value)
    assert "s3cr3t-value" not in str(error.value)


@pytest.mark.parametrize("value", ["0", "-5", "60", "75"])
def test_risk_flag_threshold_must_sit_between_zero_and_high_risk(monkeypatch, value):
    monkeypatch.setenv("RISK_FLAG_THRESHOLD", value)
    with pytest.raises(ValidationError):
        _settings()


def test_risk_flag_threshold_defaults_to_15(monkeypatch):
    monkeypatch.delenv("RISK_FLAG_THRESHOLD", raising=False)
    assert _settings().RISK_FLAG_THRESHOLD == 15.0
    monkeypatch.setenv("RISK_FLAG_THRESHOLD", "22.5")
    assert _settings().RISK_FLAG_THRESHOLD == 22.5


def test_env_example_lists_exactly_the_settings_fields():
    """.env.example is the reference for operators, so it must not drift from Settings."""
    keys = set()
    for line in ENV_EXAMPLE.read_text().splitlines():
        match = re.match(r"^([A-Z][A-Z0-9_]*)=", line.strip())
        if match:
            keys.add(match.group(1))
    assert keys == set(Settings.model_fields)
