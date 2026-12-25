"""The Python helpers behind the shell scripts."""

import base64
import configparser
import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
URL = "postgresql://demo@localhost:5433/demo"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


env_setup = load("env_setup")
isolation = load("check_test_isolation")
lint = load("lint_imports")


def test_fills_placeholders_once(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "APP_ENV=development\nDATABASE_URL=your-database-url-here\n"
        "PII_ENCRYPTION_KEY=your-pii-encryption-key-here"  # no final newline
    )
    env.chmod(0o600)
    assert env_setup.fill_env(env, URL) == ["DATABASE_URL", "PII_ENCRYPTION_KEY"]
    first = env.read_bytes()
    values = dict(line.split("=", 1) for line in env.read_text().splitlines())
    assert values["DATABASE_URL"] == URL and values["APP_ENV"] == "development"
    assert len(base64.b64decode(values["PII_ENCRYPTION_KEY"])) == 32
    assert env.stat().st_mode & 0o777 == 0o600
    assert env_setup.fill_env(env, "postgresql://other/x") == []
    assert env.read_bytes() == first


@pytest.mark.parametrize(
    "line", ["DATABASE_URL=postgresql://mine/db", 'export DATABASE_URL="postgresql://mine/db"  # note']
)
def test_existing_values_are_kept(tmp_path, line):
    env = tmp_path / ".env"
    env.write_text(f"{line}\nPII_ENCRYPTION_KEY=demo-existing-value\nOTHER=1\n")
    before = env.read_bytes()
    assert env_setup.fill_env(env, URL) == []
    assert env.read_bytes() == before


def test_absent_variables_are_appended(tmp_path):
    env = tmp_path / ".env"
    env.write_text("LLM_API_KEY=demo")
    env_setup.fill_env(env, URL)
    assert env.read_text().startswith(f"LLM_API_KEY=demo\nDATABASE_URL={URL}\nPII_ENCRYPTION_KEY=")


def test_asks_only_for_unset_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "TMS_BASE_URL=https://your-tms-base-url-here\nTMS_API_KEY=demo-existing-value\n"
        "LLM_API_KEY=your-llm-api-key-here\n"
    )
    answers = iter(["has a space", "http://demo.invalid"])
    asked = []

    def hidden(prompt):
        asked.append(prompt.split()[0])
        return ""  # skipped

    assert env_setup.ask_env(env, lambda _: next(answers), hidden) == ["TMS_BASE_URL"]
    assert asked == ["LLM_API_KEY"]
    assert env.read_text() == (
        "TMS_BASE_URL=http://demo.invalid\nTMS_API_KEY=demo-existing-value\n"
        "LLM_API_KEY=your-llm-api-key-here\n"
    )


def test_keeps_the_encryption_key_in_a_new_env_file(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.write_text("PII_ENCRYPTION_KEY=demo-old-key\nTMS_API_KEY=demo\n")
    new.write_text("PII_ENCRYPTION_KEY=your-pii-encryption-key-here\nTMS_API_KEY=your-tms-api-key-here\n")
    assert env_setup.keep_key(old, new) == ["PII_ENCRYPTION_KEY"]
    assert new.read_text() == "PII_ENCRYPTION_KEY=demo-old-key\nTMS_API_KEY=your-tms-api-key-here\n"


def test_isolation_check(tmp_path):
    for suite in ("unit", "integration"):
        (tmp_path / "tests" / suite).mkdir(parents=True)
    assert isolation.violations(tmp_path) == []
    (tmp_path / "tests/unit/test_a.py").write_text("from tests.integration import x\n")
    (tmp_path / "tests/integration/test_b.py").write_text("from ..unit.helpers import y\n")
    (tmp_path / "tests/fakes").mkdir()
    assert len(isolation.violations(tmp_path)) == 3


def config(text: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    parser.read_string(text)
    return parser


def test_lint_leaves_out_only_missing_modules(tmp_path):
    (tmp_path / "app/a").mkdir(parents=True)
    (tmp_path / "app/a/__init__.py").touch()
    parser = config(
        "[importlinter:contract:x]\nsource_modules =\n app.a\n app.gone\nforbidden_modules =\n httpx\n"
        "[importlinter:contract:y]\nprotected_modules =\n app.gone\nallowed_importers =\n app.a\n"
    )
    assert lint.filtered(parser, tmp_path) == ["app.gone"]
    assert parser["importlinter:contract:x"]["source_modules"].split() == ["app.a"]
    assert not parser.has_section("importlinter:contract:y")
