"""Расчёт плана переоценки: каталог + курсы → решения по каждой позиции."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from . import guardrails
from .catalog import CatalogItem
from .config import Config
from .fx import deviation_pct
from .pricing import PriceInputs, calculate_price
from .rates import MissingRate, Rate, RateBook, StaleRate


@dataclass
class Line:
    item: CatalogItem
    rate: Rate | None
    markup_pct: Decimal
    rounding: str
    old_price: Decimal | None
    new_price: Decimal | None
    decision: guardrails.Decision

    def as_row(self) -> dict:
        return {
            "avito_id": self.item.avito_id,
            "sku": self.item.sku,
            "supplier": self.item.supplier,
            "currency": self.item.currency,
            "base_price": self.item.base_price,
            "rate": self.rate.value if self.rate else None,
            "rate_date": self.rate.date.isoformat() if self.rate else None,
            "markup_pct": self.markup_pct,
            "rounding": self.rounding,
            "old_price": self.old_price,
            "new_price": self.new_price,
            "status": self.decision.status,
            "reason": self.decision.reason,
        }


@dataclass
class Plan:
    lines: list[Line] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def by_status(self, status: str) -> list[Line]:
        return [ln for ln in self.lines if ln.decision.status == status]

    def summary(self) -> dict[str, int]:
        out = {s: 0 for s in (guardrails.APPLY, guardrails.SKIP, guardrails.HOLD, guardrails.BLOCK)}
        for ln in self.lines:
            out[ln.decision.status] += 1
        return out


def build_plan(
    cfg: Config,
    items: list[CatalogItem],
    rates: RateBook,
    published: dict[str, Decimal],
    today: date | None = None,
    force_stale: bool = False,
    cbr: dict[str, Decimal] | None = None,
) -> Plan:
    """Считает новые цены. Бросает MissingRate / StaleRate до любых расчётов."""
    today = today or date.today()
    active = [it for it in items if it.active]
    max_age = int(cfg.rates["max_age_days"])

    # 1. Курсы: все сразу, чтобы подсказать все недостающие команды одним списком.
    missing: list[tuple[str, str]] = []
    resolved: dict[tuple[str, str], Rate] = {}
    for it in active:
        key = (it.supplier, it.currency)
        if key in resolved or it.currency == "RUB":
            continue
        try:
            resolved[key] = rates.resolve(it.supplier, it.currency)
        except MissingRate:
            missing.append(key)
    if missing:
        raise MissingRate(missing)

    plan = Plan()
    stale = [r for r in resolved.values() if RateBook.is_stale(r, today, max_age)]
    if stale:
        uniq = {(r.supplier, r.currency): r for r in stale}
        if not force_stale:
            raise StaleRate(list(uniq.values()), max_age)
        for r in uniq.values():
            plan.warnings.append(f"Курс {r.supplier}/{r.currency} от {r.date} устарел, прогон по --force-stale")

    if cbr:
        warn = Decimal(str(cfg.rates["cbr_warn_deviation_pct"]))
        for r in {(r.supplier, r.currency): r for r in resolved.values()}.values():
            ref = cbr.get(r.currency)
            if ref:
                dev = deviation_pct(r.value, ref)
                if abs(dev) > warn:
                    plan.warnings.append(
                        f"Курс {r.supplier}/{r.currency} = {r.value} отличается от ЦБ ({ref:.2f}) на {dev:+.1f}%"
                    )

    # 2. Цены и решения.
    limits = dict(cfg.guardrails)
    for it in active:
        rate = resolved.get((it.supplier, it.currency)) if it.currency != "RUB" else None
        markup = it.markup_pct if it.markup_pct is not None else cfg.markup_for(it.markup_group)
        rounding = it.rounding or cfg.pricing["default_rounding"]
        old = published.get(it.avito_id)
        if it.base_price is None or it.base_price <= 0:
            decision = guardrails.Decision(guardrails.BLOCK, None, "нет базовой цены в каталоге")
            plan.lines.append(Line(it, rate, markup, rounding, old, None, decision))
            continue
        new = calculate_price(
            PriceInputs(
                base_price=it.base_price,
                currency=it.currency,
                rate=rate.value if rate else Decimal(1),
                markup_pct=markup,
                buffer_pct=Decimal(str(cfg.pricing["buffer_pct"])),
                vat_pct=Decimal(str(cfg.pricing["vat_pct"])),
                rounding=rounding,
            )
        )
        item_limits = dict(limits)
        if it.min_price is not None:
            item_limits["min_price_rub"] = it.min_price
        if it.max_price is not None:
            item_limits["max_price_rub"] = it.max_price
        decision = guardrails.evaluate(old, new, item_limits)
        plan.lines.append(Line(it, rate, markup, rounding, old, new, decision))
    return plan
