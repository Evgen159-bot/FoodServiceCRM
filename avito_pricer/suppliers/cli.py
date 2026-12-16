"""Команды для прайсов поставщиков.

    inspect FILE              посмотреть структуру файла и найденные колонки
    parse   FILE -s CODE      разобрать прайс, получить отчёт
    match   FILE -s CODE      сопоставить с каталогом, отчёт в out/match_CODE.csv
    sync    FILE -s CODE      обновить base_price в каталоге

CODE — имя YAML-файла в папке suppliers/ (например rosholod → suppliers/rosholod.yaml).
Для нечётких совпадений: откройте отчёт match, поставьте approved=1 у проверенных
строк и запустите sync с --report.
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..catalog import load_catalog, save_catalog
from ..config import load_config
from ..rates import normalize_supplier
from .matcher import BACKEND, match_items, normalize_key
from .parser import PriceListError, SupplierConfig, _match_columns, _read_rows, parse_price_list


def _supplier_cfg(cfg, code: str | None, file: Path) -> SupplierConfig:
    if code:
        p = Path(code)
        if not p.suffix:
            p = cfg.path("suppliers_dir") / f"{code}.yaml"
        if not p.exists():
            raise PriceListError(f"Нет конфига поставщика {p}. Скопируйте suppliers/example.yaml.")
        return SupplierConfig.load(p)
    return SupplierConfig(code=file.stem, name=file.stem)


def cmd_inspect(cfg, args) -> int:
    path = Path(args.file)
    scfg = _supplier_cfg(cfg, args.supplier, path) if args.supplier else SupplierConfig("x", "x")
    sheet, rows = _read_rows(path, scfg.sheet)
    print(f"Файл: {path}\nЛист: {sheet}\nСтрок: {len(rows)}")
    for i, row in enumerate(rows[:40]):
        cols = _match_columns(row, scfg.columns)
        if "price" in cols and ("sku" in cols or "name" in cols):
            print(f"Строка заголовков: {i + 1}")
            print("Колонки: " + ", ".join(f"{k} → {row[v]!s} (№{v + 1})" for k, v in cols.items()))
            for r in rows[i + 1:i + 1 + args.rows]:
                print("  | " + " | ".join("" if c is None else str(c) for c in r[:8]))
            return 0
    print("Строка заголовков не найдена автоматически. Первые строки файла:")
    for r in rows[:15]:
        print("  | " + " | ".join("" if c is None else str(c) for c in r[:8]))
    return 1


def _print_report(rep) -> None:
    print(f"Поставщик: {rep.supplier}, лист «{rep.sheet}», заголовки в строке {rep.header_row}")
    print(f"Позиций с ценой: {len(rep.items)}  без цены: {len(rep.no_price)}  "
          f"дублей: {len(rep.duplicates)}  категорий: {len(rep.categories)}  мусорных строк: {rep.junk_rows}")
    if rep.no_price:
        print("\nБез цены (не публикуются, проверьте):")
        for row, sku, name, raw in rep.no_price[:30]:
            print(f"  стр.{row}: {sku} {name[:50]} [{raw or 'пусто'}]")
    if rep.duplicates:
        print("\nДубли артикулов (взята первая строка):")
        for row, sku in rep.duplicates[:30]:
            print(f"  стр.{row}: {sku}")


def cmd_parse(cfg, args) -> int:
    path = Path(args.file)
    rep = parse_price_list(path, _supplier_cfg(cfg, args.supplier, path))
    _print_report(rep)
    if args.show:
        print()
        for it in rep.items[: args.show]:
            print(f"  {it.sku:<18} {it.price:>12} {it.currency}  {it.name[:60]}")
    return 0


def _catalog_for(items, scfg: SupplierConfig):
    names = {normalize_supplier(scfg.name), normalize_supplier(scfg.code)}
    return [it for it in items if normalize_supplier(it.supplier) in names]


def _run_match(cfg, args):
    path = Path(args.file)
    scfg = _supplier_cfg(cfg, args.supplier, path)
    rep = parse_price_list(path, scfg)
    catalog = load_catalog(cfg.path("catalog"))
    mine = _catalog_for(catalog, scfg)
    results = match_items(rep.items, mine)
    return scfg, rep, catalog, mine, results


def cmd_match(cfg, args) -> int:
    scfg, rep, _catalog, mine, results = _run_match(cfg, args)
    by_sku = {normalize_key(it.sku): it for it in rep.items}
    out = Path(args.out) if args.out else cfg.root / "out" / f"match_{scfg.code}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["price_sku", "price_name", "price", "currency", "avito_id", "catalog_sku", "strategy",
                    "score", "approved"])
        for r in results:
            it = by_sku.get(normalize_key(r.price_sku))
            w.writerow([r.price_sku, r.price_name, it.price if it else "", it.currency if it else "",
                        r.avito_id or "", r.catalog_sku or "", r.strategy, r.score, int(r.approved)])
    counts: dict[str, int] = {}
    for r in results:
        counts[r.strategy] = counts.get(r.strategy, 0) + 1
    matched_ids = {r.avito_id for r in results if r.avito_id}
    print(f"Каталог поставщика: {len(mine)} позиций, прайс: {len(rep.items)}, сравнение: {BACKEND}")
    print("  " + "  ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    missing = [it for it in mine if it.avito_id not in matched_ids]
    if missing:
        print(f"\nВ каталоге есть, в прайсе не найдено ({len(missing)}):")
        for it in missing[:30]:
            print(f"  {it.avito_id} {it.sku} {it.title[:50]}")
    fuzzy = [r for r in results if r.strategy == "fuzzy_name"]
    if fuzzy:
        print(f"\nНечёткие совпадения ({len(fuzzy)}) НЕ применяются сами. Проверьте и поставьте approved=1 в {out}")
    print(f"\nОтчёт: {out}")
    return 0


def cmd_sync(cfg, args) -> int:
    path = Path(args.file)
    scfg = _supplier_cfg(cfg, args.supplier, path)
    rep = parse_price_list(path, scfg)
    prices = {normalize_key(it.sku): it for it in rep.items}
    catalog = load_catalog(cfg.path("catalog"))
    links: list[tuple[str, str]] = []  # (avito_id, price_sku)
    if args.report:
        with Path(args.report).open(encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh, delimiter=";"):
                if row.get("approved") == "1" and row.get("avito_id"):
                    links.append((row["avito_id"], row["price_sku"]))
    else:
        mine = _catalog_for(catalog, scfg)
        links = [(r.avito_id, r.price_sku) for r in match_items(rep.items, mine) if r.approved and r.avito_id]
    by_id = {it.avito_id: it for it in catalog}
    changed = 0
    for avito_id, price_sku in links:
        item, p = by_id.get(avito_id), prices.get(normalize_key(price_sku))
        if not item or not p:
            continue
        if item.base_price != p.price or item.currency != p.currency:
            print(f"  {avito_id} {item.sku}: {item.base_price} {item.currency} → {p.price} {p.currency}")
            item.base_price, item.currency = p.price, p.currency
            changed += 1
    if args.dry_run:
        print(f"\nБудет изменено: {changed}. Каталог не тронут (--dry-run).")
        return 0
    if changed:
        cat_path = cfg.path("catalog")
        bdir = cfg.path("backup_dir")
        bdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cat_path, bdir / f"catalog_{datetime.now():%Y%m%d_%H%M%S}.csv")
        save_catalog(cat_path, catalog)
    print(f"\nОбновлено базовых цен: {changed}. Дальше: runner plan")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="python -m avito_pricer.suppliers.cli", description="Прайсы поставщиков")
    p.add_argument("-c", "--config", default="config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("inspect")
    s.add_argument("file")
    s.add_argument("-s", "--supplier")
    s.add_argument("--rows", type=int, default=8)
    s = sub.add_parser("parse")
    s.add_argument("file")
    s.add_argument("-s", "--supplier")
    s.add_argument("--show", type=int, default=10, help="сколько позиций показать")
    s = sub.add_parser("match")
    s.add_argument("file")
    s.add_argument("-s", "--supplier", required=True)
    s.add_argument("--out")
    s = sub.add_parser("sync")
    s.add_argument("file")
    s.add_argument("-s", "--supplier", required=True)
    s.add_argument("--report", help="отчёт match с проставленным approved=1")
    s.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    cfg = load_config(args.config)
    try:
        return {"inspect": cmd_inspect, "parse": cmd_parse, "match": cmd_match, "sync": cmd_sync}[args.cmd](cfg, args)
    except PriceListError as exc:
        print(f"[ОШИБКА] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
