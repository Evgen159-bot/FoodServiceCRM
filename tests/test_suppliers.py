from decimal import Decimal as D

import pytest

from avito_pricer.catalog import CatalogItem
from avito_pricer.suppliers.matcher import match_items, normalize_key
from avito_pricer.suppliers.parser import PriceItem, SupplierConfig, parse_price, parse_price_list


@pytest.mark.parametrize(
    "raw,expected",
    [
        (3900, D(3900)),
        (3900.0, D(3900)),
        (2400.000, D(2400)),
        ("2 400,00", D(2400)),
        ("158 000", D(158000)),
        ("158 000 руб.", D(158000)),
        ("1,234.50", D("1234.50")),
        ("12,5", D("12.50")),
        (float("nan"), None),   # регрессия: Decimal('NaN') > 0 бросал исключение
        (None, None),
        ("", None),
        ("по запросу", None),
        ("Звоните", None),
        ("abc", None),
        (0, None),
        (-5, None),
    ],
)
def test_parse_price(raw, expected):
    assert parse_price(raw) == expected


def test_dirty_price_list(dirty_price):
    rep = parse_price_list(dirty_price, SupplierConfig("rosholod", "Росхолод", currency="USD"))
    assert rep.header_row == 7
    skus = [it.sku for it in rep.items]
    assert skus == ["CM107-S", "СМ108-S", "CM110-S", "VRC-80", "ZZ-404"]
    prices = {it.sku: it.price for it in rep.items}
    assert prices["СМ108-S"] == D(1420)
    assert str(prices["CM110-S"]) == "2400"  # без хвостов .000
    assert rep.categories == ["Холодильные шкафы", "Витрины"]
    # регрессия: строка с артикулом и ценой «по запросу» не должна считаться категорией
    assert [(sku, raw) for _, sku, _, raw in rep.no_price] == [("VRC-77", "по запросу")]
    assert [sku for _, sku in rep.duplicates] == ["CM107-S"]
    assert all(it.currency == "USD" for it in rep.items)
    assert rep.items[0].category == "Холодильные шкафы"


def test_normalize_key_cyrillic_twins():
    assert normalize_key("СМ108-S") == normalize_key("CM108-S")
    assert normalize_key(" cm108 – s ") == "CM108-S"
    assert normalize_key("КПЭМ-60/7Т") == "KПЭM-607T"


def _cat(avito_id, sku, title=""):
    return CatalogItem(avito_id, sku, "Росхолод", D(1), "USD", title=title)


def _p(sku, name=""):
    return PriceItem(sku, name, D(1), "USD", "", 1)


def test_matching_strategies():
    catalog = [
        _cat("A", "CM107-S", "Шкаф холодильный POLAIR CM107-S"),
        _cat("B", "CM108-S"),
        _cat("C", "CM110-SD"),
        _cat("D", "KX-1", "Льдогенератор Brema CB 184"),
    ]
    res = {r.price_sku: r for r in match_items(
        [_p("СМ108-S"), _p("POLAIR CM107-S"), _p("CM110-S"), _p("XX-99", "Льдогенератор Brema CB-184")],
        catalog,
    )}
    assert (res["СМ108-S"].strategy, res["СМ108-S"].avito_id, res["СМ108-S"].approved) == ("exact", "B", True)
    assert (res["POLAIR CM107-S"].strategy, res["POLAIR CM107-S"].avito_id) == ("partial", "A")
    # CM110-S не должен «частично» совпасть с CM110-SD
    assert res["CM110-S"].strategy in ("unmatched", "fuzzy_name") and not res["CM110-S"].approved
    # нечёткое совпадение по названию никогда не применяется само
    assert res["XX-99"].strategy == "fuzzy_name"
    assert res["XX-99"].avito_id == "D"
    assert res["XX-99"].approved is False
