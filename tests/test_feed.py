from decimal import Decimal as D
from pathlib import Path

from avito_pricer.catalog import load_catalog
from avito_pricer.feed import build_feed_from_catalog, patch_feed_prices, read_feed_prices, validate_feed

ROOT = Path(__file__).resolve().parents[1]
FEED = (ROOT / "examples" / "feed_source.xml").read_text(encoding="utf-8")


def test_read_prices():
    prices = read_feed_prices(FEED)
    assert prices["POL-CM107S"] == D(129990)
    assert len(prices) == 5


def test_patch_changes_only_price_and_keeps_cdata():
    res = patch_feed_prices(FEED, {"POL-CM107S": D(131990), "NOPE": D(1000)})
    assert res.patched == ["POL-CM107S"]
    assert res.not_found == ["NOPE"]
    assert "<Price>131990</Price>" in res.text
    assert "<![CDATA[<p>Шкаф холодильный <strong>POLAIR CM107-S</strong>, 700 л.</p>]]>" in res.text
    # всё, кроме одной цены, байт-в-байт
    assert res.text.replace("131990", "129990") == FEED


def test_patch_same_price_is_noop():
    res = patch_feed_prices(FEED, {"POL-CM107S": D(129990)})
    assert res.text == FEED and res.unchanged == ["POL-CM107S"] and not res.patched


def test_patch_id_in_cdata_and_missing_price_tag():
    xml = "<Ads>\n  <Ad>\n    <Id><![CDATA[X1]]></Id>\n    <Title>t</Title>\n  </Ad>\n</Ads>\n"
    res = patch_feed_prices(xml, {"X1": D(5000)})
    assert res.inserted_price_tag == ["X1"]
    assert read_feed_prices(res.text)["X1"] == D(5000)


def test_validate():
    assert validate_feed(FEED).ok
    dup = FEED.replace("<Id>POL-CM108S</Id>", "<Id>POL-CM107S</Id>")
    rep = validate_feed(dup)
    assert not rep.ok and any("повторяется" in e for e in rep.errors)
    assert not validate_feed("<Ads><Ad>").ok


def test_build_feed():
    items = load_catalog(ROOT / "examples" / "catalog.csv")
    xml, warnings = build_feed_from_catalog(items, {it.avito_id: D(100000) for it in items})
    rep = validate_feed(xml)
    assert rep.ok and rep.ads == len(items) and not warnings
    assert "<![CDATA[" in xml
