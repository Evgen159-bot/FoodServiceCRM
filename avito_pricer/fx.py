"""Курс ЦБ РФ с cbr-xml-daily.ru.

Курс ЦБ не используется как источник цен: только как эталон для сверки
курсов, введённых вручную по каждому поставщику (ловит опечатки вида 8.35 вместо 83.5).
Если источник недоступен, переоценка продолжается без сверки.
"""

from __future__ import annotations

import json
import urllib.request
from decimal import Decimal

DEFAULT_URL = "https://www.cbr-xml-daily.ru/daily_json.js"


def parse_cbr_json(payload: dict) -> dict[str, Decimal]:
    rates: dict[str, Decimal] = {"RUB": Decimal(1)}
    for code, item in (payload.get("Valute") or {}).items():
        try:
            value = Decimal(str(item["Value"])) / Decimal(str(item.get("Nominal", 1)))
        except (KeyError, ArithmeticError):
            continue
        rates[code.upper()] = value
    return rates


def fetch_cbr_rates(url: str = DEFAULT_URL, timeout: float = 10.0) -> dict[str, Decimal] | None:
    """Возвращает {валюта: рублей за 1 единицу} или None, если источник недоступен."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "avito-pricer/0.2"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:  # сеть, JSON, что угодно: сверка не критична
        return None
    return parse_cbr_json(payload)


def deviation_pct(value: Decimal, reference: Decimal) -> Decimal:
    return (Decimal(value) - Decimal(reference)) / Decimal(reference) * 100
