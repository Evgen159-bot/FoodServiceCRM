"""XML-фид Автозагрузки Авито.

Два режима:
- patch: в существующем фиде меняется только содержимое <Price>. Id, описания
  с CDATA, фото и характеристики остаются байт-в-байт. Это самый безопасный путь.
- build: сборка фида с нуля из каталога, пока Автозагрузка ещё не настроена.
  Набор тегов нужно сверить с шаблоном категории на autoload.avito.ru/format
  (раздел «Оборудование для бизнеса») до первой загрузки.

Правка идёт по тексту, а не через XML-парсер: ElementTree теряет CDATA
и меняет форматирование, а неполный или изменённый фид грозит снятием объявлений.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal
from xml.sax.saxutils import escape

from .catalog import CatalogItem

AD_RE = re.compile(r"<Ad\b[^>]*>.*?</Ad>", re.S)
ID_RE = re.compile(r"<Id>\s*(?:<!\[CDATA\[(.*?)\]\]>|([^<]*))\s*</Id>", re.S)
PRICE_RE = re.compile(r"(<Price>)([^<]*)(</Price>)")


def _fmt_price(price: Decimal) -> str:
    price = Decimal(price)
    if price == price.to_integral_value():
        return str(int(price))
    return f"{price:.2f}"


def read_feed_prices(xml_text: str) -> dict[str, Decimal | None]:
    """{Id объявления: текущая цена} по существующему фиду."""
    out: dict[str, Decimal | None] = {}
    for m in AD_RE.finditer(xml_text):
        block = m.group(0)
        idm = ID_RE.search(block)
        if not idm:
            continue
        ad_id = (idm.group(1) if idm.group(1) is not None else idm.group(2)).strip()
        pm = PRICE_RE.search(block)
        price = None
        if pm and pm.group(2).strip():
            try:
                price = Decimal(pm.group(2).strip().replace(" ", ""))
            except Exception:
                price = None
        out[ad_id] = price
    return out


@dataclass
class PatchResult:
    text: str
    patched: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    inserted_price_tag: list[str] = field(default_factory=list)


def patch_feed_prices(xml_text: str, prices: dict[str, Decimal]) -> PatchResult:
    """Меняет <Price> у объявлений из prices. Остальной текст не трогается."""
    result = PatchResult(text="")
    remaining = dict(prices)
    pieces: list[str] = []
    last = 0
    for m in AD_RE.finditer(xml_text):
        block = m.group(0)
        idm = ID_RE.search(block)
        ad_id = None
        if idm:
            ad_id = (idm.group(1) if idm.group(1) is not None else idm.group(2)).strip()
        if ad_id is None or ad_id not in remaining:
            continue
        new_price = _fmt_price(remaining.pop(ad_id))
        pm = PRICE_RE.search(block)
        if pm:
            if pm.group(2).strip() == new_price:
                result.unchanged.append(ad_id)
                continue
            new_block = block[: pm.start(2)] + new_price + block[pm.end(2):]
        else:
            close = block.rfind("</Ad>")
            indent = re.search(r"\n([ \t]*)<Id>", block)
            pad = indent.group(1) if indent else ""
            new_block = block[:close] + f"{pad}<Price>{new_price}</Price>\n" + block[close:]
            result.inserted_price_tag.append(ad_id)
        pieces.append(xml_text[last:m.start()])
        pieces.append(new_block)
        last = m.end()
        result.patched.append(ad_id)
    pieces.append(xml_text[last:])
    result.text = "".join(pieces)
    result.not_found = sorted(remaining)
    return result


@dataclass
class ValidationReport:
    ok: bool
    ads: int
    errors: list[str]


def validate_feed(xml_text: str) -> ValidationReport:
    """Базовая проверка до загрузки. Окончательная — autoload.avito.ru/format/xmlcheck/."""
    errors: list[str] = []
    try:
        root = ET.fromstring(xml_text.encode("utf-8"))
    except ET.ParseError as exc:
        return ValidationReport(False, 0, [f"XML не разбирается: {exc}"])
    if root.tag != "Ads":
        errors.append(f"Корневой тег должен быть <Ads>, найден <{root.tag}>")
    ads = root.findall("Ad")
    ids: set[str] = set()
    for i, ad in enumerate(ads, start=1):
        ad_id = (ad.findtext("Id") or "").strip()
        if not ad_id:
            errors.append(f"Объявление №{i}: пустой Id")
            continue
        if ad_id in ids:
            errors.append(f"Id {ad_id} повторяется: на Авито это дубль объявления")
        ids.add(ad_id)
        price = (ad.findtext("Price") or "").strip()
        if not price:
            errors.append(f"Id {ad_id}: нет цены")
        else:
            try:
                if Decimal(price) <= 0:
                    errors.append(f"Id {ad_id}: цена {price} не больше нуля")
            except Exception:
                errors.append(f"Id {ad_id}: цена {price!r} не число")
    return ValidationReport(not errors, len(ads), errors)


def _cdata(text: str) -> str:
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


BUILD_REQUIRED = ("category", "goods_type", "title", "description", "address")


def build_feed_from_catalog(items: list[CatalogItem], prices: dict[str, Decimal]) -> tuple[str, list[str]]:
    """Собирает фид с нуля. Возвращает (xml, предупреждения).

    Позиции без обязательных полей в фид не попадают: неполное объявление
    Авито отклонит, а пустое поле лучше увидеть в отчёте, чем на витрине.
    """
    warnings: list[str] = []
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<Ads formatVersion="3" target="Avito.ru">']
    for it in items:
        if it.avito_id not in prices:
            continue
        missing = [f for f in BUILD_REQUIRED if not getattr(it, f)]
        if missing:
            warnings.append(f"{it.avito_id} ({it.sku}): не заполнено {', '.join(missing)} — пропущено")
            continue
        lines.append("  <Ad>")
        lines.append(f"    <Id>{escape(it.avito_id)}</Id>")
        lines.append(f"    <Category>{escape(it.category)}</Category>")
        lines.append(f"    <GoodsType>{escape(it.goods_type)}</GoodsType>")
        lines.append(f"    <Title>{escape(it.title)}</Title>")
        lines.append(f"    <Description>{_cdata(it.description)}</Description>")
        lines.append(f"    <Price>{_fmt_price(prices[it.avito_id])}</Price>")
        lines.append(f"    <Address>{escape(it.address)}</Address>")
        if it.condition:
            lines.append(f"    <Condition>{escape(it.condition)}</Condition>")
        images = [u.strip() for u in it.images.split("|") if u.strip()]
        if images:
            lines.append("    <Images>")
            for url in images:
                lines.append(f'      <Image url="{escape(url, {chr(34): "&quot;"})}"/>')
            lines.append("    </Images>")
        lines.append("  </Ad>")
    lines.append("</Ads>")
    return "\n".join(lines) + "\n", warnings
