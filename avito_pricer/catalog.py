"""Каталог товаров (data/catalog.csv) — источник истины для цен.

Обязательные колонки: avito_id, sku, supplier, base_price, currency.
Необязательные: title, markup_group, markup_pct, rounding, min_price, max_price, active.
Для режима build (сборка фида с нуля) нужны ещё: category, goods_type,
description, images (через «|»), address, condition.

avito_id — значение тега <Id> в фиде. Оно никогда не меняется:
смена Id = новое объявление, дубль и потеря позиций в выдаче.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path

REQUIRED = ("avito_id", "sku", "supplier", "base_price", "currency")


class CatalogError(Exception):
    pass


@dataclass
class CatalogItem:
    avito_id: str
    sku: str
    supplier: str
    base_price: Decimal | None
    currency: str
    title: str = ""
    markup_group: str = ""
    markup_pct: Decimal | None = None
    rounding: str = ""
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    active: bool = True
    category: str = ""
    goods_type: str = ""
    description: str = ""
    images: str = ""
    address: str = ""
    condition: str = ""
    extra: dict = field(default_factory=dict)


def _dec(value: str | None, column: str, row_no: int) -> Decimal | None:
    value = (value or "").strip().replace(" ", "").replace(" ", "").replace(",", ".")
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise CatalogError(f"Строка {row_no}: в колонке {column} не число: {value!r}") from exc


def _detect_dialect(sample: str) -> type[csv.Dialect] | csv.Dialect:
    try:
        return csv.Sniffer().sniff(sample, delimiters=";,\t")
    except csv.Error:
        return csv.excel


def load_catalog(path: Path) -> list[CatalogItem]:
    path = Path(path)
    if not path.exists():
        raise CatalogError(f"Каталог не найден: {path}")
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), dialect=_detect_dialect(text[:4096]))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in headers]
    if missing:
        raise CatalogError(f"В каталоге нет колонок: {', '.join(missing)}")
    known = {f.name for f in fields(CatalogItem)}
    items: list[CatalogItem] = []
    seen: set[str] = set()
    for row_no, row in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        if not any(row.values()):
            continue
        avito_id = row["avito_id"]
        if not avito_id:
            raise CatalogError(f"Строка {row_no}: пустой avito_id")
        if avito_id in seen:
            raise CatalogError(f"Строка {row_no}: avito_id {avito_id} повторяется")
        seen.add(avito_id)
        items.append(
            CatalogItem(
                avito_id=avito_id,
                sku=row["sku"],
                supplier=row["supplier"],
                base_price=_dec(row["base_price"], "base_price", row_no),
                currency=(row["currency"] or "RUB").upper(),
                title=row.get("title", ""),
                markup_group=row.get("markup_group", ""),
                markup_pct=_dec(row.get("markup_pct"), "markup_pct", row_no),
                rounding=row.get("rounding", ""),
                min_price=_dec(row.get("min_price"), "min_price", row_no),
                max_price=_dec(row.get("max_price"), "max_price", row_no),
                active=row.get("active", "1") not in ("0", "false", "False", "нет", "no"),
                category=row.get("category", ""),
                goods_type=row.get("goods_type", ""),
                description=row.get("description", ""),
                images=row.get("images", ""),
                address=row.get("address", ""),
                condition=row.get("condition", ""),
                extra={k: v for k, v in row.items() if k not in known},
            )
        )
    return items


def save_catalog(path: Path, items: list[CatalogItem]) -> None:
    """Сохраняет каталог (используется командой sync из suppliers)."""
    cols = [f.name for f in fields(CatalogItem) if f.name != "extra"]
    extra_cols: list[str] = []
    for it in items:
        for k in it.extra:
            if k not in extra_cols:
                extra_cols.append(k)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols + extra_cols)
        for it in items:
            row = []
            for c in cols:
                v = getattr(it, c)
                if isinstance(v, bool):
                    v = "1" if v else "0"
                row.append("" if v is None else str(v))
            row += [it.extra.get(c, "") for c in extra_cols]
            w.writerow(row)
