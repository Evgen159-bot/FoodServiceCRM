"""Сопоставление артикулов прайса с каталогом.

Три стратегии, автоматически применяются только первые две:
  exact       — совпадение нормализованного артикула;
  partial     — однозначное вхождение (CM107-S в «POLAIR CM107-S»), ровно один кандидат;
  fuzzy_name  — похожее название; НИКОГДА не применяется само, идёт в отчёт с approved=0.
Ошибочная связка артикула — это неверная цена на витрине, она дороже пары минут ручной проверки.

Нормализация учитывает кириллических двойников: «СМ108-S» (кириллица) = «CM108-S» (латиница).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

try:  # rapidfuzz быстрее и точнее, но необязателен
    from rapidfuzz import fuzz as _rf_fuzz

    BACKEND = "rapidfuzz"
except ImportError:  # pragma: no cover - зависит от окружения
    _rf_fuzz = None
    BACKEND = "difflib"

CYR_TO_LAT = str.maketrans({
    "А": "A", "В": "B", "С": "C", "Е": "E", "Ё": "E", "Н": "H", "К": "K", "М": "M",
    "О": "O", "Р": "P", "Т": "T", "Х": "X", "У": "Y", "І": "I",
})
DASHES = re.compile(r"[‐-―−_]")


def normalize_key(sku: str) -> str:
    s = (sku or "").strip().upper()
    s = s.translate(CYR_TO_LAT)
    s = DASHES.sub("-", s)
    s = re.sub(r"[\s./]+", "", s)
    return s


def tokens(sku: str) -> set[str]:
    return {normalize_key(t) for t in re.split(r"[\s/,;]+", sku or "") if t.strip()}


def similarity(a: str, b: str) -> float:
    a, b = (a or "").lower(), (b or "").lower()
    if _rf_fuzz is not None:
        return _rf_fuzz.token_set_ratio(a, b) / 100
    return SequenceMatcher(None, a, b).ratio()


@dataclass
class MatchResult:
    price_sku: str
    price_name: str
    avito_id: str | None
    catalog_sku: str | None
    strategy: str  # exact | partial | fuzzy_name | unmatched
    score: float
    approved: bool


def match_items(price_items, catalog_items, fuzzy_threshold: float = 0.8) -> list[MatchResult]:
    """price_items: PriceItem; catalog_items: CatalogItem одного поставщика."""
    by_key: dict[str, list] = {}
    for it in catalog_items:
        by_key.setdefault(normalize_key(it.sku), []).append(it)
    keys = list(by_key)
    catalog_tokens = {ck: set().union(*(tokens(c.sku) for c in by_key[ck])) for ck in keys}
    results: list[MatchResult] = []
    for p in price_items:
        k = normalize_key(p.sku)
        hit = by_key.get(k)
        if hit and len(hit) == 1:
            c = hit[0]
            results.append(MatchResult(p.sku, p.name, c.avito_id, c.sku, "exact", 1.0, True))
            continue
        if len(k) >= 4:
            # вхождение целым словом: «POLAIR CM107-S» ↔ «CM107-S», но не «CM107-S» ↔ «CM107-SD»
            p_tokens = tokens(p.sku)
            cands = [ck for ck in keys if len(ck) >= 4 and (ck in p_tokens or k in catalog_tokens[ck])]
            if len(cands) == 1 and len(by_key[cands[0]]) == 1:
                c = by_key[cands[0]][0]
                results.append(MatchResult(p.sku, p.name, c.avito_id, c.sku, "partial", 0.9, True))
                continue
        best, best_score = None, 0.0
        if p.name:
            for c in catalog_items:
                sc = similarity(p.name, c.title or c.sku)
                if sc > best_score:
                    best, best_score = c, sc
        if best is not None and best_score >= fuzzy_threshold:
            results.append(MatchResult(p.sku, p.name, best.avito_id, best.sku, "fuzzy_name",
                                       round(best_score, 3), False))
        else:
            results.append(MatchResult(p.sku, p.name, None, None, "unmatched", round(best_score, 3), False))
    return results
