import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.config import Settings, get_settings, load_settings, parse_duration
from app.core.enums import Priority
from app.core.errors import ConfigError

EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
COMPOSE_ONLY = {"POSTGRES_PASSWORD"}


@pytest.mark.parametrize(
    ("text", "seconds"), [("35s", 35), ("5m", 300), ("12h", 43200), ("1d", 86400), ("250ms", 0.25)]
)
def test_durations(text, seconds):
    assert parse_duration(text) == timedelta(seconds=seconds)


@pytest.mark.parametrize("bad", ["", "35", "5 m", "-5s", "1.5h", "5x"])
def test_bad_durations(bad):
    with pytest.raises(ValueError):
        parse_duration(bad)


def test_defaults():
    settings = get_settings()
    assert settings.eval_turn_time_limit == timedelta(seconds=35)
    assert settings.rate_ceilings == {Priority.P0: 27, Priority.P1: 20, Priority.P2: 12, Priority.P3: 8}
    assert settings.live_channel == "webchat"
    assert settings.llm_model == "deepseek-flash"
    assert settings.eval_hooks_enabled is False
    assert settings.database_url is None


def test_env_example_lists_every_setting_and_loads():
    names = set(re.findall(r"^([A-Z0-9_]+)=", EXAMPLE.read_text(), re.MULTILINE))
    assert names == {field.upper() for field in Settings.model_fields} | COMPOSE_ONLY
    settings = load_settings(EXAMPLE)  # placeholders and empty values count as not set
    assert settings.database_url is None and settings.tms_api_key is None
    assert settings.tms_base_url is None and settings.price_llm_input_per_mtok is None


def test_unknown_variables_are_ignored_and_secrets_hidden(tmp_path):
    env = tmp_path / ".env"
    env.write_text("WHATSAPP_ACCESS_TOKEN=demo-unused\nLLM_API_KEY=demo-llm-key\nPOLL_INTERVAL=2m\n")
    settings = load_settings(env)
    assert settings.poll_interval == timedelta(minutes=2)
    assert settings.require("llm_api_key").get_secret_value() == "demo-llm-key"
    assert "demo-llm-key" not in repr(settings)


def test_missing_required_setting_names_the_variable():
    with pytest.raises(ConfigError, match="DATABASE_URL is not set"):
        get_settings().require("database_url")


def test_invalid_value_is_not_echoed(monkeypatch):
    monkeypatch.setenv("RATE_CEILING_P0", "do-not-echo")
    with pytest.raises(ConfigError) as error:
        load_settings()
    assert "RATE_CEILING_P0" in str(error.value) and "do-not-echo" not in str(error.value)
