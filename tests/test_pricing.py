from decimal import Decimal as D

import pytest

from avito_pricer.pricing import PriceInputs, apply_rounding, calculate_price


@pytest.mark.parametrize(
    "rule,price,expected",
    [
        ("none", "1234.567", "1234.57"),
        ("int", "1234.5", "1235"),
        ("up_10", "1231", "1240"),
        ("up_10", "1240", "1240"),
        ("up_100", "1201", "1300"),
        ("psych_90", "1234", "1290"),
        ("psych_90", "1290", "1290"),
        ("psych_90", "1291", "1390"),
        ("psych_990", "149120", "149990"),
        ("psych_990", "149990", "149990"),
        ("psych_990", "149995", "150990"),
        ("psych_990", "950", "990"),  # ниже 1000 работает как psych_90
        ("psych_990", "0", "0"),
    ],
)
def test_rounding(rule, price, expected):
    assert apply_rounding(D(price), rule) == D(expected)


def test_unknown_rounding():
    with pytest.raises(ValueError):
        apply_rounding(D(100), "magic")


def test_rub_ignores_rate_and_buffer():
    p = PriceInputs(D(10000), "RUB", rate=D(90), markup_pct=D(20), buffer_pct=D(3), rounding="int")
    assert calculate_price(p) == D(12000)


def test_currency_formula():
    # 1000 USD × 84 × 1.03 × 1.30 = 112 476 → 112 990
    p = PriceInputs(D(1000), "USD", rate=D(84), markup_pct=D(30), buffer_pct=D(3), rounding="psych_990")
    assert calculate_price(p) == D(112990)


def test_vat_and_markup():
    p = PriceInputs(D(100), "EUR", rate=D(100), markup_pct=D(10), vat_pct=D(20), rounding="none")
    assert calculate_price(p) == D("13200.00")


def test_zero_base_rejected():
    with pytest.raises(ValueError):
        calculate_price(PriceInputs(D(0), "USD", rate=D(84), markup_pct=D(30)))
