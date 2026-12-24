from decimal import Decimal

import pytest

from app.recorder.details import UnmaskedDetail, check_details
from app.recorder.pricing import llm_cost_inr
from app.understanding import masker


def masked(value: str) -> masker.MaskedText:
    return masker.MaskedText(value, _token=masker._MASKER_TOKEN)


def test_details_accept_numbers_codes_and_masked_text():
    out = check_details(
        {
            "attempt": 2,
            "confidence": 0.9,
            "replayed": False,
            "code": "BAD_DATE",
            "none": None,
            "ids": ["01J0ABC", "rto"],
            "note": masked("call [phone number] tomorrow"),
        }
    )
    assert out["note"] == "call [phone number] tomorrow" and type(out["note"]) is str
    assert out["ids"] == ["01J0ABC", "rto"] and out["replayed"] is False


@pytest.mark.parametrize(
    "value",
    ["Flat 4, MG Road", "a code with space", "मेरा पता", "x" * 65, "", ["ok", "not ok"], {"a": 1}, object()],
)
def test_details_reject_free_text(value):
    with pytest.raises(UnmaskedDetail) as error:
        check_details({"note": value})
    assert error.value.fields == {"key": "note"}
    assert "MG Road" not in str(error.value)


def test_a_bad_key_is_not_echoed():
    with pytest.raises(UnmaskedDetail) as error:
        check_details({"Asha Rao": 1})
    assert error.value.fields == {"key": "?"}


def cost(**overrides):
    values = {
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_hit_tokens": 0,
        "input_price": Decimal("10"),
        "cached_input_price": Decimal("1"),
        "output_price": Decimal("40"),
    }
    return llm_cost_inr(**(values | overrides))


def test_cost_with_all_prices():
    assert cost() == Decimal("0.0180")
    assert cost(cache_hit_tokens=600) == Decimal("0.0126")


def test_cost_without_a_cached_price_charges_hits_in_full():
    assert cost(cache_hit_tokens=600, cached_input_price=None) == Decimal("0.0180")


@pytest.mark.parametrize("name", ["input_price", "output_price"])
def test_cost_is_null_while_a_price_is_unset(name):
    assert cost(**{name: None}) is None
