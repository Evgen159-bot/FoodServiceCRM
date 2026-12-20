"""Готовит рабочие папки и файлы для заполнения. Ничего не перезаписывает.

Запуск из корня проекта:  python scripts/setup_workspace.py
В PyCharm: конфигурация «0. Подготовить рабочие папки».
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FOLDERS = ["data", "data/prices", "out", "out/backup"]
COPIES = [
    (".env.example", ".env", "ключи Avito API"),
    ("config.example.yaml", "config.yaml", "наценки, НДС, округление"),
    ("templates/avito/catalog.csv", "data/catalog.csv", "каталог объявлений"),
]


def main(root: Path = ROOT) -> int:
    for folder in FOLDERS:
        (root / folder).mkdir(parents=True, exist_ok=True)
    print("Папки data/, data/prices/, out/ готовы.\n")

    to_fill = []
    for src, dst, what in COPIES:
        target = root / dst
        if target.exists():
            print(f"  уже есть   {dst}")
        else:
            shutil.copyfile(root / src, target)
            print(f"  создан     {dst}")
        to_fill.append((dst, what))

    print("\nЗаполните:")
    for dst, what in to_fill:
        print(f"  {dst:<20} {what}")
    print("\nКак заполнять каталог: templates/avito/README.md")
    print("Затем в PyCharm: «1. Avito: проверить ключи».")
    return 0


if __name__ == "__main__":
    sys.exit(main())
