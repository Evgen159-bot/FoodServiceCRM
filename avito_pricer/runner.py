"""Командная строка переоценки.

Порядок первого запуска:  init-state → set-rate → plan → apply
Ежедневный цикл:          set-rate → plan → (approve) → apply

Коды выхода: 0 — ок, 2 — ошибка настроек/каталога, 4 — нет курса,
5 — курс устарел, 6 — batch-guard остановил прогон, 7 — курс похож на опечатку,
8 — фид не прошёл проверку, 9 — ошибка Avito API.

Через Avito API (ключи в .env):  api-status → pull-items → init-state --from-api →
plan → apply --via api (холостой) → apply --via api --confirm --limit 10
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from . import api_cmds, guardrails, notify
from .avito_api import AvitoApiError
from .catalog import CatalogError, load_catalog
from .config import ConfigError, load_config
from .engine import Plan, build_plan
from .feed import build_feed_from_catalog, patch_feed_prices, read_feed_prices, validate_feed
from .fx import fetch_cbr_rates
from .rates import MissingRate, RateBook, StaleRate, SuspiciousRate
from .storage import Storage

EXIT_CONFIG, EXIT_MISSING_RATE, EXIT_STALE, EXIT_BATCH, EXIT_SUSPICIOUS, EXIT_INVALID = 2, 4, 5, 6, 7, 8
EXIT_API = 9


def _out(msg: str = "") -> None:
    print(msg)


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def _money(v: Decimal | None) -> str:
    if v is None:
        return "—"
    return f"{v:,.0f}".replace(",", " ")


# --- общие шаги ---------------------------------------------------------

def _make_plan(cfg, store: Storage, args) -> Plan:
    items = load_catalog(cfg.path("catalog"))
    rates = RateBook(cfg.path("rates"))
    cbr = None if getattr(args, "no_cbr", False) else fetch_cbr_rates(cfg.rates["cbr_url"])
    return build_plan(cfg, items, rates, store.published_prices(),
                      force_stale=getattr(args, "force_stale", False), cbr=cbr)


def _print_plan(plan: Plan) -> None:
    for w in plan.warnings:
        _out(f"[ВНИМАНИЕ] {w}")
    s = plan.summary()
    _out(f"Позиций: {len(plan.lines)}  APPLY {s['APPLY']}  SKIP {s['SKIP']}  HOLD {s['HOLD']}  BLOCK {s['BLOCK']}")
    for status in (guardrails.BLOCK, guardrails.HOLD, guardrails.APPLY):
        lines = plan.by_status(status)
        if not lines:
            continue
        _out(f"\n{status}:")
        for ln in lines[:50]:
            _out(f"  {ln.item.avito_id:<14} {ln.item.sku:<16} {_money(ln.old_price):>12} → "
                 f"{_money(ln.new_price):>12}  {ln.decision.reason}")
        if len(lines) > 50:
            _out(f"  … и ещё {len(lines) - 50}, полный список в --csv")


def _write_csv(plan: Plan, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [ln.as_row() for ln in plan.lines]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["avito_id"], delimiter=";")
        w.writeheader()
        for r in rows:
            w.writerow({k: "" if v is None else v for k, v in r.items()})
    _out(f"\nПлан сохранён: {path}")


# --- команды ------------------------------------------------------------

def cmd_init_state(cfg, store, args) -> int:
    if args.from_api:
        return api_cmds.cmd_init_state_api(cfg, store, args)
    src = Path(args.feed) if args.feed else cfg.path("feed_source")
    if not src.exists():
        _err(f"Фид не найден: {src}. Если Автозагрузка ещё не настроена, состояние "
             "заполнится после первой публикации (apply в режиме build).")
        return EXIT_CONFIG
    prices = {k: v for k, v in read_feed_prices(src.read_text(encoding="utf-8")).items() if v is not None}
    store.replace_published(prices)
    _out(f"Состояние заполнено из {src}: {len(prices)} объявлений с ценой.")
    return 0


def cmd_set_rate(cfg, store, args) -> int:
    book = RateBook(cfg.path("rates"))
    on_date = date.fromisoformat(args.date) if args.date else date.today()
    cbr = None if args.no_check else fetch_cbr_rates(cfg.rates["cbr_url"])
    if cbr is None and not args.no_check:
        _out("[ВНИМАНИЕ] курс ЦБ недоступен, сверка пропущена")
    given = {"USD": args.usd, "EUR": args.eur, "CNY": args.cny}
    given = {k: v for k, v in given.items() if v is not None}
    if not given and not args.alias:
        _err("Укажите хотя бы один курс: --usd / --eur / --cny")
        return EXIT_CONFIG
    block = Decimal(str(cfg.rates["cbr_block_deviation_pct"]))
    for cur, value in given.items():
        try:
            dev = book.set_rate(args.supplier, cur, Decimal(value), on_date, args.note or "",
                                reference=(cbr or {}).get(cur), block_deviation_pct=block, no_check=args.no_check)
        except SuspiciousRate as exc:
            _err(f"[ОШИБКА] {exc}")
            _err("Курс не записан.")
            return EXIT_SUSPICIOUS
        dev_s = f" (ЦБ {dev:+.1f}%)" if dev is not None else ""
        _out(f"{args.supplier}: {cur} = {value} на {on_date}{dev_s}")
    for alias in args.alias or []:
        book.add_alias(args.supplier, alias)
        _out(f"{args.supplier}: добавлен алиас «{alias}»")
    book.save()
    return 0


def cmd_rates(cfg, store, args) -> int:
    book = RateBook(cfg.path("rates"))
    cbr = None if args.no_cbr else fetch_cbr_rates(cfg.rates["cbr_url"])
    max_age = int(cfg.rates["max_age_days"])
    today = date.today()
    rows = book.all_rates()
    if not rows:
        _out("Курсов пока нет. Пример: python -m avito_pricer.runner set-rate -s Росхолод --usd 84.00")
        return 0
    _out(f"{'Поставщик':<28}{'Вал.':<6}{'Курс':>10}  {'Дата':<12}{'ЦБ':>10}  Статус")
    for r in sorted(rows, key=lambda r: (r.supplier, r.currency)):
        ref = (cbr or {}).get(r.currency)
        ref_s = f"{ref:.2f}" if ref else "—"
        status = "устарел" if RateBook.is_stale(r, today, max_age) else "ок"
        if ref:
            status += f", ЦБ {(r.value - ref) / ref * 100:+.1f}%"
        _out(f"{r.supplier:<28}{r.currency:<6}{r.value:>10}  {r.date.isoformat():<12}{ref_s:>10}  {status}")
    return 0


def cmd_plan(cfg, store, args) -> int:
    plan = _make_plan(cfg, store, args)
    run_id = store.start_run("plan")
    store.record(run_id, [ln.as_row() for ln in plan.lines])
    _print_plan(plan)
    try:
        guardrails.check_batch([ln.decision for ln in plan.lines], cfg.guardrails)
        store.finish_run(run_id, "ok")
    except guardrails.BatchBlocked as exc:
        store.finish_run(run_id, "batch_blocked", str(exc))
        _err(f"\n[СТОП] {exc}")
        if args.csv:
            _write_csv(plan, Path(args.csv))
        return EXIT_BATCH
    if args.csv:
        _write_csv(plan, Path(args.csv))
    if plan.by_status(guardrails.HOLD):
        _out("\nHOLD-позиции не опубликуются без подтверждения: approve <avito_id ...> или approve --all")
    return 0


def _backup(cfg, path: Path) -> Path | None:
    if not path.exists():
        return None
    bdir = cfg.path("backup_dir")
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / f"feed_{datetime.now():%Y%m%d_%H%M%S_%f}.xml"
    shutil.copy2(path, dst)
    return dst


def cmd_apply(cfg, store, args) -> int:
    via = args.via or cfg.raw["avito"]["publish_via"]
    if via == "api":
        plan = _make_plan(cfg, store, args)
        _print_plan(plan)
        _out("")
        return api_cmds.cmd_apply_api(cfg, store, plan, args)
    if args.confirm or args.limit is not None or args.ids:
        _err("--confirm, --limit и --ids работают только с --via api")
        return EXIT_CONFIG
    plan = _make_plan(cfg, store, args)
    run_id = store.start_run("apply")
    try:
        guardrails.check_batch([ln.decision for ln in plan.lines], cfg.guardrails)
    except guardrails.BatchBlocked as exc:
        store.record(run_id, [ln.as_row() for ln in plan.lines])
        store.finish_run(run_id, "batch_blocked", str(exc))
        _print_plan(plan)
        _err(f"\n[СТОП] {exc}")
        return EXIT_BATCH

    to_publish: dict[str, Decimal] = {}
    approved_used: list[tuple[str, Decimal]] = []
    for ln in plan.lines:
        st = ln.decision.status
        if st == guardrails.APPLY:
            to_publish[ln.item.avito_id] = ln.new_price
        elif st == guardrails.HOLD and store.is_approved(ln.item.avito_id, ln.new_price):
            to_publish[ln.item.avito_id] = ln.new_price
            approved_used.append((ln.item.avito_id, ln.new_price))

    out_path = cfg.path("feed_out")
    # patch — пока есть исходный фид Автозагрузки; build — пока его нет (фид собирается из каталога)
    mode = args.mode or ("patch" if cfg.path("feed_source").exists() else "build")
    source = out_path if out_path.exists() else cfg.path("feed_source")

    if mode == "patch":
        if not source.exists():
            _err(f"Нет исходного фида {source}. Для сборки с нуля: apply --mode build")
            return EXIT_CONFIG
        if not to_publish:
            store.record(run_id, [ln.as_row() for ln in plan.lines])
            store.finish_run(run_id, "no_changes")
            _print_plan(plan)
            _out("\nИзменений для публикации нет. Фид не тронут.")
            return 0
        res = patch_feed_prices(source.read_text(encoding="utf-8"), to_publish)
        new_text = res.text
        published_now = {k: to_publish[k] for k in res.patched + res.unchanged}
        if res.not_found:
            _out(f"[ВНИМАНИЕ] в фиде нет объявлений: {', '.join(res.not_found[:20])}")
    else:
        items = [ln.item for ln in plan.lines]
        prices: dict[str, Decimal] = {}
        for ln in plan.lines:
            aid = ln.item.avito_id
            if aid in to_publish:
                prices[aid] = to_publish[aid]
            elif ln.old_price is not None:
                prices[aid] = ln.old_price  # SKIP/HOLD/BLOCK: остаётся прежняя цена
        new_text, warnings = build_feed_from_catalog(items, prices)
        for w in warnings:
            _out(f"[ВНИМАНИЕ] {w}")
        published_now = {k: v for k, v in read_feed_prices(new_text).items() if v is not None}
        if out_path.exists() and out_path.read_text(encoding="utf-8") == new_text:
            store.record(run_id, [ln.as_row() for ln in plan.lines])
            store.finish_run(run_id, "no_changes")
            _out("Изменений нет. Фид не тронут.")
            return 0

    report = validate_feed(new_text)
    if report.ok and report.ads == 0:
        store.record(run_id, [ln.as_row() for ln in plan.lines])
        store.finish_run(run_id, "empty_feed")
        _print_plan(plan)
        _out("\nВ фид не попало ни одного объявления: пустой фид снял бы всё с публикации, он не записан."
             "\nПодтвердите первые цены (approve) и повторите apply.")
        return 0
    if not report.ok:
        store.finish_run(run_id, "invalid_feed", "; ".join(report.errors[:5]))
        _err("[СТОП] Новый фид не прошёл проверку, публикация отменена:")
        for e in report.errors[:20]:
            _err(f"  {e}")
        return EXIT_INVALID

    backup = _backup(cfg, out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(new_text, encoding="utf-8")
    store.set_published(published_now)
    for aid, price in approved_used:
        store.mark_approval_used(aid, price)
    rows = []
    for ln in plan.lines:
        r = ln.as_row()
        r["published"] = ln.item.avito_id in published_now and published_now[ln.item.avito_id] == ln.new_price
        rows.append(r)
    store.record(run_id, rows)
    store.finish_run(run_id, "ok", f"mode={mode}")
    _print_plan(plan)
    _out(f"\nФид записан: {out_path} (режим {mode}, объявлений {report.ads}, изменено цен {len(to_publish)})")
    if backup:
        _out(f"Предыдущая версия: {backup}")
    notify.send(f"Переоценка: опубликовано {len(to_publish)}, HOLD {len(plan.by_status('HOLD'))}, "
                f"BLOCK {len(plan.by_status('BLOCK'))}", cfg.raw["notify"]["channel"])
    return 0


def cmd_holds(cfg, store, args) -> int:
    rows = store.last_holds()
    if not rows:
        _out("HOLD-позиций в последнем прогоне нет.")
        return 0
    for r in rows:
        _out(f"{r['avito_id']:<14} {r['sku'] or '':<16} {r['old_price'] or '—':>12} → {r['new_price']:>12}  {r['reason']}")
    return 0


def cmd_approve(cfg, store, args) -> int:
    rows = store.last_holds()
    if not args.all:
        wanted = set(args.ids)
        rows = [r for r in rows if r["avito_id"] in wanted]
        unknown = wanted - {r["avito_id"] for r in rows}
        if unknown:
            _err(f"Нет среди HOLD последнего прогона: {', '.join(sorted(unknown))}")
    for r in rows:
        store.approve(r["avito_id"], Decimal(r["new_price"]))
        _out(f"Подтверждено: {r['avito_id']} → {r['new_price']}")
    if rows:
        _out("Цены уйдут в публикацию при следующем apply, если расчёт не изменится.")
    return 0


def cmd_validate(cfg, store, args) -> int:
    path = Path(args.path) if args.path else cfg.path("feed_out")
    if not path.exists():
        _err(f"Файл не найден: {path}")
        return EXIT_CONFIG
    rep = validate_feed(path.read_text(encoding="utf-8"))
    _out(f"{path}: объявлений {rep.ads}, ошибок {len(rep.errors)}")
    for e in rep.errors:
        _out(f"  {e}")
    if rep.ok:
        _out("Базовая проверка пройдена. Перед первой загрузкой проверьте фид на autoload.avito.ru/format/xmlcheck/")
    return 0 if rep.ok else EXIT_INVALID


def cmd_rollback(cfg, store, args) -> int:
    if (args.via or cfg.raw["avito"]["publish_via"]) == "api":
        return api_cmds.cmd_rollback_api(cfg, store, args)
    bdir = cfg.path("backup_dir")
    backups = sorted(bdir.glob("feed_*.xml")) if bdir.exists() else []
    if args.backup:
        target = Path(args.backup)
    elif backups:
        target = backups[-1]
    else:
        _err("Бэкапов нет.")
        return EXIT_CONFIG
    out_path = cfg.path("feed_out")
    _backup(cfg, out_path)
    text = target.read_text(encoding="utf-8")
    out_path.write_text(text, encoding="utf-8")
    prices = {k: v for k, v in read_feed_prices(text).items() if v is not None}
    store.replace_published(prices)
    run_id = store.start_run("rollback", str(target))
    store.finish_run(run_id, "ok", str(target))
    _out(f"Восстановлен фид из {target}. Цены вернутся на Авито при следующей загрузке фида.")
    return 0


def cmd_history(cfg, store, args) -> int:
    rows = store.history(args.avito_id)
    if not rows:
        _out("Истории нет.")
    for r in rows:
        _out(f"{r['started_at']} {r['mode']:<6} {r['status']:<6} {r['old_price'] or '—':>10} → {r['new_price'] or '—':>10}"
             f"  курс {r['rate'] or '—'} от {r['rate_date'] or '—'}, наценка {r['markup_pct']}%, {r['rounding']}"
             f"{'  [опубликовано]' if r['published'] else ''}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m avito_pricer.runner", description="Переоценка цен на Авито")
    p.add_argument("-c", "--config", default="config.yaml", help="путь к config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init-state", help="запомнить текущие цены из фида")
    s.add_argument("--feed", help="путь к фиду (по умолчанию paths.feed_source)")
    s.add_argument("--from-api", action="store_true", help="взять текущие цены с Авито через API")

    s = sub.add_parser("set-rate", help="ввести курс поставщика")
    s.add_argument("-s", "--supplier", required=True)
    s.add_argument("--usd")
    s.add_argument("--eur")
    s.add_argument("--cny")
    s.add_argument("--date", help="дата курса YYYY-MM-DD, по умолчанию сегодня")
    s.add_argument("--note", help="комментарий, например «прайс от 17.08»")
    s.add_argument("--alias", action="append", help="другое написание имени поставщика")
    s.add_argument("--no-check", action="store_true", help="не сверять с ЦБ")

    s = sub.add_parser("rates", help="показать курсы")
    s.add_argument("--no-cbr", action="store_true")

    for name in ("plan", "apply"):
        s = sub.add_parser(name, help="рассчитать без публикации" if name == "plan" else "рассчитать и записать фид")
        s.add_argument("--force-stale", action="store_true", help="разрешить устаревшие курсы")
        s.add_argument("--no-cbr", action="store_true", help="не сверять с ЦБ")
        if name == "plan":
            s.add_argument("--csv", help="сохранить полный план в CSV")
        else:
            s.add_argument("--mode", choices=("patch", "build"), help="по умолчанию patch, если есть фид")
            s.add_argument("--via", choices=("feed", "api"), help="куда публиковать (по умолчанию avito.publish_via)")
            s.add_argument("--confirm", action="store_true", help="api: действительно отправить цены на Авито")
            s.add_argument("--limit", type=int, help="api: не больше N объявлений за прогон")
            s.add_argument("--ids", nargs="+", help="api: только эти avito_id каталога")
            s.add_argument("--no-verify", action="store_true", help="api: не перечитывать цены после записи")

    sub.add_parser("holds", help="HOLD-позиции последнего прогона")
    s = sub.add_parser("approve", help="подтвердить HOLD")
    s.add_argument("ids", nargs="*")
    s.add_argument("--all", action="store_true")

    s = sub.add_parser("validate", help="проверить фид")
    s.add_argument("path", nargs="?")

    s = sub.add_parser("rollback", help="вернуть предыдущий фид")
    s.add_argument("--backup", help="конкретный файл бэкапа")
    s.add_argument("--via", choices=("feed", "api"), help="откат фида или цен, изменённых через API")
    s.add_argument("--run", type=int, help="api: номер прогона apply (по умолчанию последний)")
    s.add_argument("--confirm", action="store_true", help="api: действительно вернуть цены на Авито")

    sub.add_parser("api-status", help="проверить ключи Avito API и настройки Автозагрузки")
    s = sub.add_parser("pull-items", help="снимок объявлений с ценами из Avito API")
    s.add_argument("--out", help="куда сохранить CSV (по умолчанию paths.avito_items)")

    s = sub.add_parser("history", help="история цены объявления")
    s.add_argument("avito_id")
    return p


COMMANDS = {
    "init-state": cmd_init_state, "set-rate": cmd_set_rate, "rates": cmd_rates, "plan": cmd_plan,
    "apply": cmd_apply, "holds": cmd_holds, "approve": cmd_approve, "validate": cmd_validate,
    "rollback": cmd_rollback, "history": cmd_history,
    "api-status": api_cmds.cmd_api_status, "pull-items": api_cmds.cmd_pull_items,
}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
        store = Storage(cfg.path("state_db"))
    except ConfigError as exc:
        _err(f"[ОШИБКА] {exc}")
        return EXIT_CONFIG
    try:
        return COMMANDS[args.cmd](cfg, store, args)
    except MissingRate as exc:
        _err("[СТОП] Нет курсов для пар поставщик/валюта. Введите их:")
        for supplier, cur in exc.missing:
            _err(f'  python -m avito_pricer.runner set-rate -s "{supplier}" --{cur.lower()} <курс>')
        return EXIT_MISSING_RATE
    except StaleRate as exc:
        _err(f"[СТОП] Курсы старше {exc.max_age_days} дн.:")
        for r in exc.stale:
            _err(f"  {r.supplier}/{r.currency} от {r.date}")
        _err("Обновите их через set-rate или запустите с --force-stale (осознанный обход).")
        return EXIT_STALE
    except CatalogError as exc:
        _err(f"[ОШИБКА каталога] {exc}")
        return EXIT_CONFIG
    except AvitoApiError as exc:
        _err(f"[ОШИБКА Avito API] {exc}")
        return EXIT_API
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
