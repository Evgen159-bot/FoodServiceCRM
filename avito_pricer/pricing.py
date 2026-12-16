"""Расчёт цены и округление.

Формула:
    base_price × курс поставщика × (1 + буфер) × (1 + НДС) × (1 + наценка) → округление

Для рублёвых позиций курс равен 1 и буфер не применяется.
Все вычисления в Decimal, чтобы не ловить ошибки float.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

ROUNDING_RULES = ("none", "int", "up_10", "up_100", "psych_90", "psych_990")

HUNDRED = Decimal(100)


def _ceil_to(value: Decimal, step: int) -> Decimal:
    step_d = Decimal(step)
    return (value / step_d).to_integral_value(rounding=ROUND_CEILING) * step_d


def apply_rounding(price: Decimal, rule: str) -> Decimal:
    """Округляет цену по правилу.

    none      — без округления, до копеек
    int       — до рубля (математически)
    up_10     — вверх до десятков
    up_100    — вверх до сотен
    psych_90  — вверх до ...90 (1 234 → 1 290)
    psych_990 — вверх до ...990 (149 120 → 149 990); ниже 1 000 работает как psych_90
    """
    price = Decimal(price)
    if price <= 0:
        return Decimal(0)
    if rule == "none":
        return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rule == "int":
        return price.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    if rule == "up_10":
        return _ceil_to(price, 10)
    if rule == "up_100":
        return _ceil_to(price, 100)
    if rule == "psych_90":
        return _ceil_to(price + 10, 100) - 10
    if rule == "psych_990":
        if price < 1000:
            return _ceil_to(price + 10, 100) - 10
        return _ceil_to(price + 10, 1000) - 10
    raise ValueError(f"Неизвестное правило округления: {rule!r}. Допустимые: {', '.join(ROUNDING_RULES)}")


@dataclass(frozen=True)
class PriceInputs:
    base_price: Decimal
    currency: str
    rate: Decimal
    markup_pct: Decimal
    buffer_pct: Decimal = Decimal(0)
    vat_pct: Decimal = Decimal(0)
    rounding: str = "psych_990"


def calculate_price(p: PriceInputs) -> Decimal:
    """Возвращает итоговую цену в рублях после округления."""
    base = Decimal(p.base_price)
    if base <= 0:
        raise ValueError("Базовая цена должна быть больше нуля")
    if p.currency.upper() == "RUB":
        rub = base
    else:
        if p.rate <= 0:
            raise ValueError(f"Курс {p.currency} должен быть больше нуля")
        rub = base * Decimal(p.rate) * (1 + Decimal(p.buffer_pct) / HUNDRED)
    rub = rub * (1 + Decimal(p.vat_pct) / HUNDRED)
    rub = rub * (1 + Decimal(p.markup_pct) / HUNDRED)
    return apply_rounding(rub, p.rounding)
