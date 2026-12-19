"""Переоценка через Avito API на поддельном Авито: в сеть тесты не ходят."""

import json
import urllib.parse
from decimal import Decimal as D

import pytest

from avito_pricer import api_cmds
from avito_pricer.avito_api import AvitoApiError, AvitoClient, load_credentials, read_env_file
from avito_pricer.runner import main

RATES = [
    ["set-rate", "-s", "Росхолод", "--usd", "84"],
    ["set-rate", "-s", "ГРК Смирновъ", "--eur", "97"],
    ["set-rate", "-s", "Современное проф. оборудование", "--cny", "11.5"],
]

# Id из файла Автозагрузки (avito_id каталога) → номер объявления на Авито
AD_TO_ITEM = {"POL-CM107S": 1001, "POL-CM108S": 1002, "ABAT-KPEM60": 1003, "HIC-VRC1": 1004}


class FakeAvito:
    def __init__(self, prices=None, autoload_enabled=False):
        self.prices = dict(prices or {1001: 120000, 1002: 150000, 1003: 330000, 1004: 70000})
        self.autoload_enabled = autoload_enabled
        self.calls: list[tuple[str, str]] = []
        self.updates: list[tuple[int, int]] = []
        self.fail_429_once = False
        self.tokens = 0

    def __call__(self, method, url, headers, body):
        parsed = urllib.parse.urlparse(url)
        path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
        self.calls.append((method, path))
        if path == "/token":
            self.tokens += 1
            form = urllib.parse.parse_qs(body.decode())
            if form.get("client_secret") != ["secret"]:
                return 400, {}, b'{"error":"invalid_client"}'
            return 200, {}, json.dumps({"access_token": f"t{self.tokens}", "expires_in": 86400}).encode()
        if headers.get("Authorization", "").split()[-1] != f"t{self.tokens}":
            return 401, {}, b"{}"
        if self.fail_429_once:
            self.fail_429_once = False
            return 429, {"Retry-After": "1"}, b"{}"
        if path == "/core/v1/accounts/self":
            return 200, {}, json.dumps({"id": 777, "name": "Тест"}).encode()
        if path == "/core/v1/items":
            page, per_page = int(qs["page"][0]), int(qs["per_page"][0])
            ids = sorted(self.prices)
            chunk = ids[(page - 1) * per_page: page * per_page]
            res = [{"id": i, "title": f"Товар {i}", "price": self.prices[i], "status": "active",
                    "url": f"https://avito.ru/{i}", "category": {"id": 1, "name": "Оборудование"}} for i in chunk]
            return 200, {}, json.dumps({"meta": {"page": page}, "resources": res}).encode()
        if path == "/autoload/v2/items/avito_ids":
            ads = qs["query"][0].split(",")
            return 200, {}, json.dumps({"items": [{"ad_id": a, "avito_id": AD_TO_ITEM.get(a)} for a in ads]}).encode()
        if path == "/autoload/v2/profile":
            return 200, {}, json.dumps({
                "autoload_enabled": self.autoload_enabled, "report_email": None,
                "feeds_data": [{"feed_name": "main", "feed_url": "https://example.com/feed.xml"}],
                "schedule": [{"rate": 100, "time_slots": [3, 15], "weekdays": [0]}],
            }).encode()
        if path.startswith("/core/v1/items/") and path.endswith("/update_price"):
            iid = int(path.split("/")[4])
            if iid not in self.prices:
                return 404, {}, b'{"error":{"code":404,"message":"Not found"}}'
            price = json.loads(body)["price"]
            assert isinstance(price, int)
            self.prices[iid] = price
            self.updates.append((iid, price))
            return 200, {}, b'{"result":{"success":true}}'
        return 404, {}, b"{}"


def _client(fake):
    return AvitoClient("id", "secret", base_url="https://api.test", transport=fake, sleep=lambda s: None)


@pytest.fixture
def fake(workdir, monkeypatch):
    f = FakeAvito()
    monkeypatch.setattr(api_cmds, "make_client", lambda cfg: _client(f))
    return f


# --- клиент ------------------------------------------------------------------

def test_env_file_and_env_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# ключи\nAVITO_CLIENT_ID="abc"\nexport AVITO_CLIENT_SECRET=xyz\n', encoding="utf-8")
    assert read_env_file(env) == {"AVITO_CLIENT_ID": "abc", "AVITO_CLIENT_SECRET": "xyz"}
    monkeypatch.delenv("AVITO_CLIENT_ID", raising=False)
    monkeypatch.delenv("AVITO_CLIENT_SECRET", raising=False)
    assert load_credentials(env) == ("abc", "xyz")
    monkeypatch.setenv("AVITO_CLIENT_ID", "from-env")
    assert load_credentials(env)[0] == "from-env"


def test_missing_credentials_message_has_no_secret(tmp_path, monkeypatch):
    monkeypatch.delenv("AVITO_CLIENT_ID", raising=False)
    monkeypatch.delenv("AVITO_CLIENT_SECRET", raising=False)
    with pytest.raises(AvitoApiError, match="AVITO_CLIENT_ID"):
        load_credentials(tmp_path / ".env")


def test_bad_secret_is_reported_without_echoing_it():
    c = AvitoClient("id", "wrong", base_url="https://api.test", transport=FakeAvito(), sleep=lambda s: None)
    with pytest.raises(AvitoApiError) as exc:
        c.self_info()
    assert "wrong" not in str(exc.value)
    assert "wrong" not in repr(c)


def test_pagination_retry_and_reauth():
    fake = FakeAvito(prices={i: 1000 + i for i in range(1, 251)})
    c = _client(fake)
    fake.fail_429_once = True
    items = c.list_items()
    assert len(items) == 250 and items[0].price == D(1001)
    fake.tokens += 1  # токен на стороне Авито «протух»
    assert c.self_info()["id"] == 777
    assert fake.calls.count(("POST", "/token")) == 2


def test_throttle_respects_rate_limit():
    now = [0.0]
    slept = []
    c = AvitoClient("id", "secret", base_url="https://api.test", transport=FakeAvito(),
                    sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)), clock=lambda: now[0])
    c.list_items()
    c.list_items()
    assert slept and abs(slept[-1] - 60 / 25) < 1e-6


def test_price_sent_as_integer_rubles():
    fake = FakeAvito()
    _client(fake).update_price(1001, D("123456.6"))
    assert fake.updates == [(1001, 123457)]


# --- команды -------------------------------------------------------------------

def test_api_status_warns_when_autoload_enabled(fake, capsys):
    fake.autoload_enabled = True
    assert main(["api-status"]) == 0
    out = capsys.readouterr().out
    assert "id 777" in out and "ВКЛЮЧЕНА" in out and "ВНИМАНИЕ" in out
    assert not fake.updates


def test_pull_items_writes_snapshot_and_links_catalog(fake, workdir, capsys):
    assert main(["pull-items"]) == 0
    text = (workdir / "data" / "avito_items.csv").read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == "item_id;title;price;status;category;url"
    assert "1001;Товар 1001;120000" in text
    assert "связано с Авито 4" in capsys.readouterr().out
    assert not fake.updates


def _prepare(fake):
    assert main(["init-state", "--from-api"]) == 0
    for cmd in RATES:
        assert main(cmd) == 0


def test_apply_api_is_dry_run_by_default(fake, capsys):
    _prepare(fake)
    before = dict(fake.prices)
    assert main(["apply", "--via", "api"]) == 0
    out = capsys.readouterr().out
    assert "Холостой прогон" in out and "ничего не изменено" in out
    assert fake.prices == before and not fake.updates


def test_apply_api_confirm_limit_and_rollback(fake, workdir, capsys):
    _prepare(fake)
    before = dict(fake.prices)
    main(["apply", "--via", "api"])
    main(["approve", "--all"])  # первые цены сильно отличаются от демо-цен → HOLD
    capsys.readouterr()
    assert main(["apply", "--via", "api", "--confirm", "--limit", "2"]) == 0
    assert len(fake.updates) == 2
    changed = {iid for iid, _ in fake.updates}
    assert all(fake.prices[i] != before[i] for i in changed)

    # повтор без изменений расчёта: уже опубликованные не трогаем
    fake.updates.clear()
    main(["apply", "--via", "api", "--confirm", "--limit", "2"])
    assert not changed & {iid for iid, _ in fake.updates}

    # откат последнего прогона: сначала холостой, потом настоящий
    fake.updates.clear()
    main(["rollback", "--via", "api"])
    assert not fake.updates
    assert main(["rollback", "--via", "api", "--confirm"]) == 0
    assert {iid for iid, _ in fake.updates} == changed
    assert all(fake.prices[i] == before[i] for i in changed)


def test_manual_price_change_on_avito_is_not_overwritten(fake, capsys):
    _prepare(fake)
    main(["apply", "--via", "api"])
    main(["approve", "--all"])
    fake.prices[1003] = 300000  # кто-то поменял цену в кабинете
    capsys.readouterr()
    main(["apply", "--via", "api", "--confirm"])
    out = capsys.readouterr().out
    assert "ABAT-KPEM60: на Авито сейчас 300 000" in out
    assert 1003 not in {iid for iid, _ in fake.updates}
    assert 1004 in {iid for iid, _ in fake.updates}


def test_item_id_column_bypasses_autoload_lookup(fake, workdir):
    cat = workdir / "data" / "catalog.csv"
    lines = cat.read_text(encoding="utf-8").splitlines()
    lines[0] += ",item_id"
    lines[1:] = [ln + f",{2000 + n}" for n, ln in enumerate(lines[1:])]
    cat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    fake.prices = {2000: 1, 2001: 1, 2002: 1, 2003: 1}
    assert main(["init-state", "--from-api"]) == 0
    assert ("GET", "/autoload/v2/items/avito_ids") not in fake.calls


def test_feed_only_flags_rejected_without_api(fake):
    assert main(["apply", "--confirm"]) == 2
