"""Создаёт «грязный» тестовый прайс с типовыми проблемами реальных файлов.

Шапка в 7-й строке, объединённые ячейки, категории, цена «по запросу»,
кириллические буквы в артикуле, хвосты Excel (2400.000), пустые строки и мусор в конце.

    python scripts/make_test_price.py examples/rosholod_test.xlsx
"""

import sys
from pathlib import Path

import openpyxl


def make(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Прайс"
    ws["A1"] = "ООО «Росхолод»"
    ws.merge_cells("A1:D1")
    ws["A2"] = "Прайс-лист дилера"
    ws["A3"] = "Цены указаны в USD"
    ws["A5"] = "Действует с 01.12.2026"
    ws.append([])
    # строка 7 — шапка
    ws["A7"], ws["B7"], ws["C7"], ws["D7"] = "Артикул", "Наименование", "Цена дилера", "Примечание"
    rows = [
        (None, "Холодильные шкафы", None, None),          # категория
        ("CM107-S", "Шкаф холодильный POLAIR CM107-S", 1150, None),
        ("СМ108-S", "Шкаф холодильный POLAIR CM108-S", "1 420,00", None),  # кириллические С и М
        ("CM110-S", "Шкаф холодильный POLAIR CM110-S", 2400.000, None),
        (None, "Витрины", None, None),                      # категория
        ("VRC-77", "Витрина холодильная", "по запросу", None),  # артикул есть, цены нет
        ("VRC-80", "Витрина холодильная 80", 3900.0, "новинка"),
        ("CM107-S", "Шкаф холодильный POLAIR CM107-S (дубль)", 1160, None),
        (None, None, None, None),
        ("ZZ-404", "Позиция, которой нет в каталоге", 990, None),
        (None, None, None, None),
        (None, "Итого позиций: 7", None, None),           # мусор
        ("Директор", None, None, None),                   # мусор
    ]
    for r in rows:
        ws.append(list(r))
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    print(make(Path(sys.argv[1] if len(sys.argv) > 1 else "examples/rosholod_test.xlsx")))
