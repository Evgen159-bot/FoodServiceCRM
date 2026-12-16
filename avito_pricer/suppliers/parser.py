"""Разбор прайсов поставщиков (xlsx, csv).

Типовые проблемы реальных прайсов, которые здесь учтены:
- шапка не в первой строке, объединённые ячейки, мусор в конце;
- строки-разделители категорий («Холодильное оборудование»);
- цены вида 3900, «2 400,00», «158 000 руб.», 2400.000 и пустые ячейки (NaN);
- цена «по запросу» — позиция не пропадает молча, а попадает в отчёт «без цены».

Строка с заполненным артикулом никогда не считается категорией.
Различия поставщиков описываются YAML-конфигом в папке suppliers/, а не кодом.
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

# Встроенные названия колонок. Сравнение без учёта регистра и пробелов.
ALIASES: dict[str, list[str]] = {
    "sku": ["артикул", "арт", "арт.", "код товара", "модель", "код модели", "article", "sku", "model",
            "партномер", "каталожный номер", "код"],
    "name": ["наименование", "название", "товар", "номенклатура", "наименование товара", "описание",
             "name", "product"],
    "price": ["цена", "цена дилера", "дилерская цена", "цена дилерская", "оптовая цена", "цена опт", "опт",
              "розничная цена", "цена розница", "ррц", "цена, руб", "цена руб", "цена, $", "цена, usd",
              "цена usd", "цена, eur", "цена eur", "стоимость", "price", "dealer price"],
    "currency": ["валюта", "currency", "вал."],
    "brand": ["бренд", "производитель", "марка", "brand", "торговая марка"],
}

JUNK_PREFIXES = ("итого", "всего", "директор", "менеджер", "подпись", "м.п", "телефон", "тел.", "e-mail", "сайт")

NO_PRICE_WORDS = ("запрос", "звоните", "уточняйте", "договорн", "нет в наличии", "снят")


class PriceListError(Exception):
    pass


@dataclass
class SupplierConfig:
    code: str
    name: str
    currency: str = "RUB"
    sheet: str | int = "auto"
    header_row: str | int = "auto"
    columns: dict[str, str] = field(default_factory=dict)
    sku_prefix_strip: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "SupplierConfig":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(
            code=data.get("code") or Path(path).stem,
            name=data.get("name") or Path(path).stem,
            currency=(data.get("currency") or "RUB").upper(),
            sheet=data.get("sheet", "auto"),
            header_row=data.get("header_row", "auto"),
            columns=data.get("columns") or {},
            sku_prefix_strip=data.get("sku_prefix_strip") or [],
        )


@dataclass
class PriceItem:
    sku: str
    name: str
    price: Decimal
    currency: str
    category: str
    row: int
    brand: str = ""


@dataclass
class ParseReport:
    supplier: str
    sheet: str
    header_row: int
    columns: dict[str, int]
    items: list[PriceItem] = field(default_factory=list)
    no_price: list[tuple[int, str, str, str]] = field(default_factory=list)  # (строка, артикул, название, значение)
    duplicates: list[tuple[int, str]] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    junk_rows: int = 0


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def normalize_price(value: Decimal) -> Decimal:
    """2400.000 → 2400, 3900.0 → 3900, 12.50 → 12.5 → 12.50 (до копеек)."""
    q = value.quantize(Decimal("0.01"))
    return q.quantize(Decimal(1)) if q == q.to_integral_value() else q


def parse_price(value: Any) -> Decimal | None:
    """Число из ячейки или None, если цены нет. Никогда не бросает исключение."""
    if _is_empty(value) or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            d = Decimal(str(value))
        except InvalidOperation:
            return None
        if d.is_nan() or d.is_infinite():
            return None
        return normalize_price(d) if d > 0 else None
    text = str(value).strip().lower()
    if any(w in text for w in NO_PRICE_WORDS):
        return None
    text = text.replace(" ", " ").replace(" ", " ")
    text = re.sub(r"(руб\.?|р\.|₽|usd|eur|cny|\$|€|¥|у\.е\.?)", "", text)
    text = text.replace(" ", "")
    if "," in text and "." in text:
        text = text.replace(",", "")  # 1,234.50
    else:
        text = text.replace(",", ".")
    m = re.fullmatch(r"-?\d+(\.\d+)?", text)
    if not m:
        return None
    d = Decimal(text)
    return normalize_price(d) if d > 0 else None


def _norm_header(value: Any) -> str:
    s = "" if _is_empty(value) else str(value)
    s = s.strip().lower().replace("ё", "е")
    s = re.sub(r"\s+", " ", s)
    return s.rstrip(":").strip()


def _match_columns(row: list[Any], overrides: dict[str, str]) -> dict[str, int]:
    headers = [_norm_header(v) for v in row]
    found: dict[str, int] = {}
    for role, name in overrides.items():
        target = _norm_header(name)
        if target in headers:
            found[role] = headers.index(target)
    for role, names in ALIASES.items():
        if role in found:
            continue
        normalized = [_norm_header(n) for n in names]
        # точное совпадение важнее «начинается с»
        for i, h in enumerate(headers):
            if h in normalized and i not in found.values():
                found[role] = i
                break
        if role not in found and role in ("price", "sku", "name"):
            for i, h in enumerate(headers):
                if h and i not in found.values() and any(h.startswith(n) for n in normalized if len(n) > 3):
                    found[role] = i
                    break
    return found


def _read_rows(path: Path, sheet: str | int) -> tuple[str, list[list[Any]]]:
    suffix = path.suffix.lower()
    if suffix in (".csv", ".txt"):
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t")
        except csv.Error:
            dialect = csv.excel
        return path.name, [list(r) for r in csv.reader(text.splitlines(), dialect)]
    if suffix in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
        if sheet == "auto":
            names = wb.sheetnames
        elif isinstance(sheet, int):
            names = [wb.sheetnames[sheet]]
        else:
            if sheet not in wb.sheetnames:
                raise PriceListError(f"Лист {sheet!r} не найден. Есть: {', '.join(wb.sheetnames)}")
            names = [sheet]
        best: tuple[str, list[list[Any]]] | None = None
        for name in names:
            ws = wb[name]
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if best is None or _header_score(rows) > _header_score(best[1]):
                best = (name, rows)
        assert best is not None
        return best
    if suffix == ".xls":
        raise PriceListError("Формат .xls не поддерживается: пересохраните файл в .xlsx")
    raise PriceListError(f"Неизвестный формат файла: {path.suffix}")


def _header_score(rows: list[list[Any]]) -> int:
    try:
        idx = _find_header(rows, {})
    except PriceListError:
        return 0
    return len(_match_columns(rows[idx], {})) * 1000 + len(rows)


def _find_header(rows: list[list[Any]], overrides: dict[str, str], limit: int = 40) -> int:
    for i, row in enumerate(rows[:limit]):
        cols = _match_columns(row, overrides)
        if "price" in cols and ("sku" in cols or "name" in cols):
            return i
    raise PriceListError("Не найдена строка с заголовками (нужны колонки цены и артикула/названия). "
                         "Укажите header_row и columns в конфиге поставщика.")


def _cell(row: list[Any], idx: int | None) -> Any:
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _text(value: Any) -> str:
    if _is_empty(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def parse_price_list(path: str | Path, cfg: SupplierConfig) -> ParseReport:
    from .matcher import normalize_key

    path = Path(path)
    sheet_name, rows = _read_rows(path, cfg.sheet)
    if cfg.header_row == "auto":
        h = _find_header(rows, cfg.columns)
    else:
        h = int(cfg.header_row) - 1
    cols = _match_columns(rows[h], cfg.columns)
    if "price" not in cols:
        raise PriceListError(f"В строке заголовков {h + 1} не найдена колонка цены")
    report = ParseReport(cfg.name, sheet_name, h + 1, cols)
    category = ""
    seen: set[str] = set()
    for i, row in enumerate(rows[h + 1:], start=h + 2):
        sku = _text(_cell(row, cols.get("sku")))
        for prefix in cfg.sku_prefix_strip:
            if sku.startswith(prefix):
                sku = sku[len(prefix):].strip()
        name = _text(_cell(row, cols.get("name")))
        raw_price = _cell(row, cols.get("price"))
        price = parse_price(raw_price)
        if not sku and not name:
            report.junk_rows += 1
            continue
        if not sku and price is None:
            # строка-разделитель категории: есть только текст
            if name and cols.get("sku") is not None and not name.lower().startswith(JUNK_PREFIXES):
                category = name
                report.categories.append(name)
            else:
                report.junk_rows += 1
            continue
        if price is None:
            if not name and _is_empty(raw_price):
                report.junk_rows += 1  # подпись вида «Директор» в колонке артикула
            else:
                report.no_price.append((i, sku, name, _text(raw_price)))
            continue
        if not sku:
            report.junk_rows += 1
            continue
        key = normalize_key(sku)
        if key in seen:
            report.duplicates.append((i, sku))
            continue
        seen.add(key)
        currency = (_text(_cell(row, cols.get("currency"))) or cfg.currency).upper()
        currency = {"РУБ": "RUB", "РУБ.": "RUB", "$": "USD", "€": "EUR", "ЮАНЬ": "CNY"}.get(currency, currency)
        report.items.append(PriceItem(sku, name, price, currency, category, i,
                                      _text(_cell(row, cols.get("brand")))))
    return report
