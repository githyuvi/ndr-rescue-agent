"""Every integrated model has every feature, and pricing turns token counts into a USD range."""

from dataclasses import fields
from datetime import date
from decimal import Decimal

import pytest

from app.core.errors import ConfigError
from app.llm.client import ModelSpec
from app.llm.prompts.base import prompt_text
from app.llm.registry import MODELS
from app.llm.types import CostRange, Usage

SPECS = list(MODELS.values())


@pytest.mark.parametrize("spec", SPECS, ids=list(MODELS))
def test_every_feature_is_there(spec):
    assert MODELS[spec.id] is spec
    for field in fields(ModelSpec):
        assert getattr(spec, field.name) not in (None, ""), field.name
    for part in (spec.pricing, spec.limits):
        assert part.source.startswith("https://") and date.fromisoformat(part.checked)
    assert spec.retry.attempts >= 1 and spec.retry.call_timeout_s > spec.retry.min_budget_s
    prompts = (spec.prompt, spec.reason_prompt)
    assert all(p.system and p.version for p in prompts)
    assert len({p.version for p in prompts}) == len({p.system for p in prompts}) == len(prompts)


def test_a_model_cannot_be_half_integrated():
    with pytest.raises(TypeError):
        ModelSpec(id="x", provider="y")


def test_a_missing_prompt_file_stops_the_start(tmp_path):
    with pytest.raises(ConfigError, match="prompt file absent.md is missing"):
        prompt_text(str(tmp_path / "absent.py"))


FLASH = MODELS["deepseek-flash"].pricing


def usd(low: str, high: str) -> CostRange:
    return CostRange(Decimal(low), Decimal(high))


def test_deepseek_flash_range_is_off_peak_to_peak():
    million = 1_000_000
    assert FLASH.cost(Usage(million, 0, 0)) == usd("0.15", "0.30")
    assert FLASH.cost(Usage(million, 0, million)) == usd("0.003", "0.006")
    assert FLASH.cost(Usage(0, million)) == usd("0.60", "1.20")
    assert FLASH.cost(Usage(1000, 200, 600)) == usd("0.00018180", "0.00036360")


def test_cache_hits_never_exceed_the_input():
    assert FLASH.cost(Usage(10, 0, 500)) == FLASH.cost(Usage(10, 0, 10))


@pytest.mark.parametrize(("low", "high"), [("2", "1"), ("-1", "1")])
def test_a_range_must_be_in_order(low, high):
    with pytest.raises(ValueError):
        usd(low, high)


@pytest.mark.parametrize(
    ("model", "expected"),
    [  # 1,000 tokens in (600 read from the cache, 100 written to it) and 200 out
        ("claude-haiku-5-5", "0.00014850"),
        ("claude-sonnet-5-6", "0.00291000"),
        ("gpt-6-luna", "0.00014850"),
        ("sarvam-105b-conversations", "0.00010167"),
    ],
)
def test_flat_prices(model, expected):
    assert MODELS[model].pricing.cost(Usage(1000, 200, 600, 100)) == usd(expected, expected)
