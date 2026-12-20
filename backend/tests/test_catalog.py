from decimal import Decimal


def search(client, auth, q, **params):
    r = client.get("/api/catalog/search", params={"q": q, **params}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def test_exact_model_first_and_offers_sorted_by_rub_price(client, auth):
    data = search(client, auth, "cm 107-s")
    first = data["items"][0]
    assert first["model"] == "CM107-S"
    prices = [Decimal(o["price_rub"]) for o in first["offers"]]
    assert prices == sorted(prices)
    # 1090 $ × 90.32 = 98 449 ₽ — дешевле, чем 101 200 ₽ у рублёвого поставщика
    assert first["offers"][0]["supplier"] == "Росхолод"
    assert Decimal(first["offers"][0]["price_rub"]) == Decimal("98449")
    assert Decimal(first["best_price_rub"]) == Decimal("98449")


def test_partial_model(client, auth):
    models = {p["model"] for p in search(client, auth, "107")["items"]}
    assert models == {"CM107-S", "CV107-S"}


def test_cyrillic_lookalike_letters(client, auth):
    # «С» и «М» набраны кириллицей
    assert search(client, auth, "СМ107")["items"][0]["model"] == "CM107-S"


def test_analogs_returned_separately(client, auth):
    data = search(client, auth, "CM107-S")
    analog_models = {p["model"] for p in data["analogs"]}
    assert "ШХ-0,7" in analog_models
    assert all(p["is_analog"] for p in data["analogs"])
    found = {p["model"] for p in data["items"]}
    assert not analog_models & found


def test_in_stock_filter(client, auth):
    offers = search(client, auth, "CM107-S", in_stock="true")["items"][0]["offers"]
    assert offers and all(o["in_stock"] for o in offers)
    assert "Современное проф. оборудование" not in {o["supplier"] for o in offers}


def test_name_search(client, auth):
    assert search(client, auth, "polair")["items"]


def test_empty_and_unknown_query(client, auth):
    assert search(client, auth, "  ")["items"] == []
    assert search(client, auth, "ZZZ999") == {"query": "ZZZ999", "items": [], "analogs": []}


def test_like_wildcards_are_literal(client, auth):
    assert search(client, auth, "%")["items"] == []
