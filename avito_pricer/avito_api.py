"""Клиент Avito API для бизнеса: только то, что нужно переоценке.

Методы (каталог https://www.avito.ru/developers/api-catalog):
- POST /token                                  — токен client_credentials, живёт 24 часа;
- GET  /core/v1/accounts/self                  — кто авторизован;
- GET  /core/v1/items                          — объявления с ценой, 25 запросов/мин, до 100 на страницу;
- POST /core/v1/items/{item_id}/update_price   — новая цена, 150 запросов/мин, цена — целое в рублях;
- GET  /autoload/v2/profile                    — настройки Автозагрузки (только чтение);
- GET  /autoload/v2/items/avito_ids            — Id из файла Автозагрузки → номер объявления на Авито.

Ключи берутся из переменных окружения или файла .env (он в .gitignore):
    AVITO_CLIENT_ID=...
    AVITO_CLIENT_SECRET=...
В лог и в исключения ключи и токен не попадают.

Сеть спрятана за `transport`, чтобы тесты шли без обращения к Авито.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Callable

BASE_URL = "https://api.avito.ru"

# Запросов в минуту по документации Авито. Для методов без указанного лимита — осторожные 60.
RATE_LIMITS = {
    "token": 10,
    "self": 60,
    "items": 25,
    "update_price": 150,
    "autoload_profile": 60,
    "autoload_ids": 60,
}

Transport = Callable[[str, str, dict, bytes | None], tuple[int, dict, bytes]]


class AvitoApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class CredentialsMissing(AvitoApiError):
    pass


def read_env_file(path: Path) -> dict[str, str]:
    """Простой разбор .env: KEY=VALUE, комментарии с #, кавычки вокруг значения снимаются."""
    out: dict[str, str] = {}
    path = Path(path)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def load_credentials(env_path: Path | None = None) -> tuple[str, str]:
    """Переменные окружения важнее .env."""
    file_vals = read_env_file(env_path) if env_path else {}
    cid = os.environ.get("AVITO_CLIENT_ID") or file_vals.get("AVITO_CLIENT_ID", "")
    secret = os.environ.get("AVITO_CLIENT_SECRET") or file_vals.get("AVITO_CLIENT_SECRET", "")
    if not cid or not secret:
        where = f" или в {env_path}" if env_path else ""
        raise CredentialsMissing(
            f"Нет ключей Avito API. Укажите AVITO_CLIENT_ID и AVITO_CLIENT_SECRET в окружении{where}."
        )
    return cid, secret


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read() or b""
    except urllib.error.URLError as exc:
        raise AvitoApiError(f"Нет связи с Авито: {exc.reason}") from exc


@dataclass
class AvitoItem:
    item_id: int
    title: str
    price: Decimal | None
    status: str
    url: str
    category: str = ""


def to_avito_price(price: Decimal) -> int:
    """Авито принимает цену целым числом рублей."""
    return int(Decimal(price).quantize(Decimal(1), rounding=ROUND_HALF_UP))


class AvitoClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        base_url: str = BASE_URL,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        max_retries: int = 3,
    ):
        self._cid = client_id
        self._secret = client_secret
        self.base_url = base_url.rstrip("/")
        self._transport = transport or _urllib_transport
        self._sleep = sleep
        self._clock = clock
        self._max_retries = max_retries
        self._token: str | None = None
        self._token_until = 0.0
        self._last_call: dict[str, float] = {}
        self._user_id: int | None = None

    def __repr__(self) -> str:  # ключи не печатаем
        return f"AvitoClient(base_url={self.base_url!r})"

    # --- служебное --------------------------------------------------------
    def _throttle(self, bucket: str) -> None:
        interval = 60.0 / RATE_LIMITS.get(bucket, 60)
        last = self._last_call.get(bucket)
        if last is not None:
            wait = last + interval - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last_call[bucket] = self._clock()

    def _fetch_token(self) -> None:
        self._throttle("token")
        body = urllib.parse.urlencode(
            {"grant_type": "client_credentials", "client_id": self._cid, "client_secret": self._secret}
        ).encode()
        status, _, raw = self._transport(
            "POST", f"{self.base_url}/token", {"Content-Type": "application/x-www-form-urlencoded"}, body
        )
        data = _json(raw)
        if status != 200 or not data.get("access_token"):
            raise AvitoApiError(f"Авито не выдал токен (HTTP {status}). Проверьте client_id и client_secret.", status)
        self._token = data["access_token"]
        # обновляем за 5 минут до истечения
        self._token_until = self._clock() + float(data.get("expires_in") or 86400) - 300

    def _auth_header(self) -> dict:
        if not self._token or self._clock() >= self._token_until:
            self._fetch_token()
        return {"Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, bucket: str, params: dict | None = None,
                 payload: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        body = json.dumps(payload).encode() if payload is not None else None
        reauth_done = False
        attempt = 0
        while True:
            self._throttle(bucket)
            headers = {**self._auth_header(), "Accept": "application/json"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            status, resp_headers, raw = self._transport(method, url, headers, body)
            if status == 401 and not reauth_done:
                self._token = None
                reauth_done = True
                continue
            if status == 429 or status >= 500:
                attempt += 1
                if attempt > self._max_retries:
                    raise AvitoApiError(f"{method} {path}: HTTP {status} после {self._max_retries} повторов", status)
                retry_after = _retry_after(resp_headers)
                self._sleep(retry_after if retry_after is not None else 2.0 * attempt)
                continue
            data = _json(raw)
            if status >= 400:
                msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
                raise AvitoApiError(f"{method} {path}: HTTP {status}{': ' + msg if msg else ''}", status)
            return data

    # --- методы -----------------------------------------------------------
    def self_info(self) -> dict:
        data = self._request("GET", "/core/v1/accounts/self", "self")
        self._user_id = data.get("id")
        return data

    def list_items(self, statuses: str = "active,old,removed,blocked,rejected", per_page: int = 100) -> list[AvitoItem]:
        """Все объявления аккаунта, постранично."""
        items: list[AvitoItem] = []
        page = 1
        while True:
            data = self._request("GET", "/core/v1/items", "items",
                                 params={"per_page": per_page, "page": page, "status": statuses})
            resources = data.get("resources") or []
            for r in resources:
                price = r.get("price")
                items.append(AvitoItem(
                    item_id=int(r["id"]),
                    title=r.get("title") or "",
                    price=Decimal(str(price)) if price is not None else None,
                    status=r.get("status") or "",
                    url=r.get("url") or "",
                    category=((r.get("category") or {}).get("name")) or "",
                ))
            if len(resources) < per_page:
                return items
            page += 1

    def update_price(self, item_id: int, price: Decimal) -> None:
        data = self._request("POST", f"/core/v1/items/{int(item_id)}/update_price", "update_price",
                             payload={"price": to_avito_price(price)})
        if not (data.get("result") or {}).get("success"):
            raise AvitoApiError(f"Авито не подтвердил новую цену для {item_id}")

    def autoload_profile(self) -> dict:
        return self._request("GET", "/autoload/v2/profile", "autoload_profile")

    def avito_ids_by_ad_ids(self, ad_ids: list[str], chunk: int = 100) -> dict[str, int | None]:
        """Id из файла Автозагрузки → номер объявления на Авито (None, если не опубликовано)."""
        out: dict[str, int | None] = {}
        for i in range(0, len(ad_ids), chunk):
            part = ad_ids[i:i + chunk]
            data = self._request("GET", "/autoload/v2/items/avito_ids", "autoload_ids",
                                 params={"query": ",".join(part)})
            for row in data.get("items") or []:
                out[str(row.get("ad_id"))] = row.get("avito_id")
        return out


def _json(raw: bytes) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _retry_after(headers: dict) -> float | None:
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                return max(0.0, float(v))
            except (TypeError, ValueError):
                return None
    return None
