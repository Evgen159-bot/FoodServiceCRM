from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from avito_pricer.fx import parse_cbr_json
from avito_pricer.rates import MissingRate, RateBook, SuspiciousRate


def test_supplier_then_default_then_error(tmp_path):
    book = RateBook(tmp_path / "rates.yaml")
    book.set_rate("Росхолод", "USD", D("84"), date.today())
    book.set_rate("_default", "EUR", D("97"), date.today())
    assert book.resolve("Росхолод", "USD").value == D(84)
    assert book.resolve("Росхолод", "EUR").value == D(97)
    with pytest.raises(MissingRate):
        book.resolve("Росхолод", "CNY")


def test_rates_are_per_supplier_and_persist(tmp_path):
    p = tmp_path / "rates.yaml"
    book = RateBook(p)
    book.set_rate("Росхолод", "EUR", D("98.5"), date.today())
    book.set_rate("ГРК Смирновъ", "EUR", D("96.0"), date.today())
    book.save()
    again = RateBook(p)
    assert again.resolve("Росхолод", "EUR").value == D("98.5")
    assert again.resolve("ГРК Смирновъ", "EUR").value == D("96.0")


def test_supplier_key_ignores_case_quotes_and_yo(tmp_path):
    # регрессия: «Росхолод» сравнивался с {"росхолод"} с учётом регистра, и проверка молча проходила
    book = RateBook(tmp_path / "rates.yaml")
    book.set_rate("Росхолод", "USD", D("84"), date.today())
    assert book.resolve("РОСХОЛОД", "USD").value == D(84)
    assert book.resolve("  росхолод ", "USD").value == D(84)
    book.set_rate("ГРК «Смирновъ»", "EUR", D("96"), date.today())
    assert book.resolve('ГРК "Смирновъ"', "EUR").value == D(96)


def test_alias(tmp_path):
    book = RateBook(tmp_path / "rates.yaml")
    book.set_rate("Росхолод", "USD", D("84"), date.today())
    book.add_alias("Росхолод", "ООО Rosholod")
    assert book.resolve("ооо rosholod", "USD").value == D(84)


def test_typo_rejected_by_cbr_reference(tmp_path):
    book = RateBook(tmp_path / "rates.yaml")
    with pytest.raises(SuspiciousRate):
        book.set_rate("Росхолод", "USD", D("8.35"), date.today(), reference=D("81.50"))
    with pytest.raises(MissingRate):
        book.resolve("Росхолод", "USD")  # курс не записан
    book.set_rate("Росхолод", "USD", D("8.35"), date.today(), reference=D("81.50"), no_check=True)


def test_staleness():
    from avito_pricer.rates import Rate

    today = date(2026, 12, 16)
    fresh = Rate("x", "USD", D(1), today - timedelta(days=3))
    old = Rate("x", "USD", D(1), today - timedelta(days=4))
    assert not RateBook.is_stale(fresh, today, 3)
    assert RateBook.is_stale(old, today, 3)


def test_cbr_nominal():
    payload = {"Valute": {"USD": {"Value": 81.5, "Nominal": 1}, "CNY": {"Value": 113.0, "Nominal": 10}}}
    rates = parse_cbr_json(payload)
    assert rates["USD"] == D("81.5")
    assert rates["CNY"] == D("11.3")


def test_typo_rejected_by_previous_rate_when_cbr_unavailable(tmp_path):
    book = RateBook(tmp_path / "rates.yaml")
    book.set_rate("Росхолод", "USD", D("84"), date.today())
    with pytest.raises(SuspiciousRate):
        book.set_rate("Росхолод", "USD", D("8.4"), date.today())
    assert book.resolve("Росхолод", "USD").value == D(84)
    book.set_rate("Росхолод", "USD", D("85.1"), date.today())


def test_every_supplier_has_own_usd_and_eur(tmp_path):
    book = RateBook(tmp_path / "rates.yaml")
    table = {
        "Росхолод": ("84.00", "98.50"),
        "ГРК Смирновъ": ("83.00", "96.00"),
        "СПО": ("85.20", "99.10"),
        "Метраном": ("82.70", "97.30"),
    }
    for name, (usd, eur) in table.items():
        book.set_rate(name, "USD", D(usd), date.today())
        book.set_rate(name, "EUR", D(eur), date.today())
    book.save()
    again = RateBook(tmp_path / "rates.yaml")
    for name, (usd, eur) in table.items():
        assert again.resolve(name, "USD").value == D(usd)
        assert again.resolve(name, "EUR").value == D(eur)
    # у нового поставщика курса нет — никаких подстановок чужого курса
    with pytest.raises(MissingRate):
        again.resolve("Новый поставщик", "USD")
