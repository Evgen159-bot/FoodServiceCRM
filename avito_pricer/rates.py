"""Курсы валют по поставщикам (data/rates.yaml).

Курс — атрибут поставщика, а не глобальная величина: у Росхолода доллар
может стоить 84, у ГРК «Смирновъ» 83, и обе цифры одновременно верны.
Курсы вводятся вручную перед прогоном командой set-rate.

Правила:
- нет курса для пары «поставщик/валюта» → прогон останавливается (никаких подстановок);
- курс старше max_age_days → прогон блокируется (обход: --force-stale);
- курс сильно отличается от ЦБ → set-rate отказывает (обход: --no-check).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from .fx import deviation_pct

DEFAULT_KEY = "_default"


def normalize_supplier(name: str) -> str:
    """Ключ поставщика без учёта регистра, ё/е, кавычек и лишних пробелов."""
    s = (name or "").strip().casefold().replace("ё", "е")
    s = re.sub(r"[\"'«»“”]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s


@dataclass(frozen=True)
class Rate:
    supplier: str
    currency: str
    value: Decimal
    date: date
    note: str = ""


class MissingRate(Exception):
    def __init__(self, missing: list[tuple[str, str]]):
        self.missing = sorted(set(missing))
        super().__init__(f"Нет курсов: {self.missing}")


class StaleRate(Exception):
    def __init__(self, stale: list[Rate], max_age_days: int):
        self.stale = stale
        self.max_age_days = max_age_days
        super().__init__(f"Устаревшие курсы: {[(r.supplier, r.currency, r.date.isoformat()) for r in stale]}")


class SuspiciousRate(Exception):
    pass


class RateBook:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.suppliers: dict[str, dict] = {}
        self._alias: dict[str, str] = {}
        if self.path.exists():
            data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            self.suppliers = data.get("suppliers") or {}
        self._rebuild_aliases()

    # --- алиасы -------------------------------------------------------
    def _rebuild_aliases(self) -> None:
        self._alias = {}
        for key, entry in self.suppliers.items():
            self._alias[normalize_supplier(key)] = key
            if entry.get("name"):
                self._alias[normalize_supplier(entry["name"])] = key
            for alias in entry.get("aliases") or []:
                self._alias[normalize_supplier(alias)] = key

    def key_for(self, supplier: str) -> str | None:
        return self._alias.get(normalize_supplier(supplier))

    def display_name(self, key: str) -> str:
        entry = self.suppliers.get(key) or {}
        return entry.get("name") or key

    def add_alias(self, supplier: str, alias: str) -> None:
        key = self.key_for(supplier) or self._ensure(supplier)
        aliases = self.suppliers[key].setdefault("aliases", [])
        if alias not in aliases:
            aliases.append(alias)
        self._rebuild_aliases()

    def _ensure(self, supplier: str) -> str:
        key = self.key_for(supplier)
        if key:
            return key
        key = normalize_supplier(supplier)
        self.suppliers[key] = {"name": supplier.strip(), "aliases": [], "rates": {}}
        self._rebuild_aliases()
        return key

    # --- чтение -------------------------------------------------------
    def _rate_from(self, key: str, currency: str) -> Rate | None:
        entry = self.suppliers.get(key) or {}
        raw = (entry.get("rates") or {}).get(currency.upper())
        if not raw:
            return None
        d = raw.get("date")
        d = d if isinstance(d, date) else date.fromisoformat(str(d))
        return Rate(self.display_name(key), currency.upper(), Decimal(str(raw["value"])), d, raw.get("note") or "")

    def resolve(self, supplier: str, currency: str) -> Rate:
        """Курс поставщика → курс по умолчанию (_default) → ошибка."""
        currency = currency.upper()
        if currency == "RUB":
            return Rate(supplier, "RUB", Decimal(1), date.today())
        key = self.key_for(supplier)
        if key:
            rate = self._rate_from(key, currency)
            if rate:
                return rate
        if DEFAULT_KEY in self.suppliers:
            rate = self._rate_from(DEFAULT_KEY, currency)
            if rate:
                return rate
        raise MissingRate([(supplier, currency)])

    def all_rates(self) -> list[Rate]:
        out = []
        for key, entry in self.suppliers.items():
            for cur in (entry.get("rates") or {}):
                r = self._rate_from(key, cur)
                if r:
                    out.append(r)
        return out

    @staticmethod
    def is_stale(rate: Rate, today: date, max_age_days: int) -> bool:
        if rate.currency == "RUB":
            return False
        return (today - rate.date).days > max_age_days

    # --- запись -------------------------------------------------------
    def set_rate(
        self,
        supplier: str,
        currency: str,
        value: Decimal,
        on_date: date,
        note: str = "",
        reference: Decimal | None = None,
        block_deviation_pct: Decimal = Decimal(25),
        no_check: bool = False,
    ) -> Decimal | None:
        """Записывает курс. Возвращает отклонение от ЦБ в % (если эталон известен)."""
        value = Decimal(str(value))
        if value <= 0:
            raise SuspiciousRate(f"Курс должен быть больше нуля, получено {value}")
        dev = None
        ref_name = "курсе ЦБ"
        if reference is None:
            # ЦБ недоступен: сверяем с прошлым курсом этого же поставщика
            key0 = self.key_for(supplier)
            prev = self._rate_from(key0, currency) if key0 else None
            if prev is not None:
                reference, ref_name = prev.value, f"прошлом курсе от {prev.date}"
        if reference is not None:
            dev = deviation_pct(value, reference)
            if abs(dev) > block_deviation_pct and not no_check:
                raise SuspiciousRate(
                    f"{currency.upper()} = {value} при {ref_name} {reference:.2f} (отклонение {dev:+.1f}%). "
                    "Похоже на опечатку. Если курс верный, добавьте --no-check."
                )
            if ref_name != "курсе ЦБ":
                dev = None
        key = self._ensure(supplier)
        self.suppliers[key].setdefault("rates", {})[currency.upper()] = {
            "value": float(value),
            "date": on_date.isoformat(),
            "note": note,
        }
        return dev

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = yaml.safe_dump({"suppliers": self.suppliers}, allow_unicode=True, sort_keys=True)
        self.path.write_text(text, encoding="utf-8")
