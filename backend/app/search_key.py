"""Ключ модели для поиска.

«CM107-S», «cm 107 s», «СМ107-S» (кириллица) и «CM107S» дают один ключ «CM107S»,
поэтому менеджер находит оборудование, как бы ни набрал модель.
Логика та же, что в avito_pricer/suppliers/matcher.py, плюс убираем дефисы.
"""

import re

CYR_TO_LAT = str.maketrans({
    "А": "A", "В": "B", "С": "C", "Е": "E", "Ё": "E", "Н": "H", "К": "K", "М": "M",
    "О": "O", "Р": "P", "Т": "T", "Х": "X", "У": "Y", "І": "I",
})
_NOISE = re.compile(r"[\s\-‐-―−_./,]+")


def model_key(text: str) -> str:
    s = (text or "").strip().upper().translate(CYR_TO_LAT)
    return _NOISE.sub("", s)
