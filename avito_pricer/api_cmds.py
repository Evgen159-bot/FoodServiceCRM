"""Команды переоценки через Avito API.

api-status            — проверка ключей и настроек Автозагрузки (только чтение);
pull-items            — снимок всех объявлений с ценами в data/avito_items.csv (только чтение);
init-state --from-api — запомнить текущие цены с Авито как опубликованные;
apply --via api       — по умолчанию холостой прогон; цены меняются только с --confirm;
rollback --via api    — вернуть цены последнего apply --via api (тоже только с --confirm).

Номер объявления на Авито (item_id) берётся из колонки item_id каталога,
а если её нет — по Id из файла Автозагрузки (avito_id каталога) через API.
"""

from __future__ import annotations

import csv
import sys
from decimal import Decimal
from pathlib import Path

from . import guardrails, notify
from .avito_api import AvitoApiError, AvitoClient, load_credentials, to_avito_price
from .catalog import CatalogItem, load_catalog

EXIT_CONFIG, EXIT_API = 2, 9


def _out(msg: str = "") -> None:
    print(msg)


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def make_client(cfg) -> AvitoClient:
    """Подменяется в тестах."""
    cid, secret = load_credentials(cfg.path("env_file"))
    return AvitoClient(cid, secret, base_url=cfg.raw["avito"]["base_url"])


def _money(v) -> str:
    return "—" if v is None else f"{Decimal(v):,.0f}".replace(",", " ")


def resolve_item_ids(client: AvitoClient, items: list[CatalogItem]) -> tuple[dict[str, int], list[str]]:
    """avito_id каталога → номер объявления на Авито. Возвращает (найденные, ненайденные)."""
    found: dict[str, int] = {}
    need_lookup: list[str] = []
    for it in items:
        raw = (it.extra.get("item_id") or "").strip()
        if raw.isdigit():
            found[it.avito_id] = int(raw)
        else:
            need_lookup.append(it.avito_id)
    if need_lookup:
        mapping = client.avito_ids_by_ad_ids(need_lookup)
        for ad_id in need_lookup:
            if mapping.get(ad_id):
                found[ad_id] = int(mapping[ad_id])
    missing = [it.avito_id for it in items if it.avito_id not in found]
    return found, missing


def _live_prices(client: AvitoClient) -> dict[int, Decimal | None]:
    return {i.item_id: i.price for i in client.list_items()}


# --- команды --------------------------------------------------------------

def cmd_api_status(cfg, store, args) -> int:
    client = make_client(cfg)
    me = client.self_info()
    _out(f"Ключи работают. Аккаунт Авито: {me.get('name') or '—'} (id {me.get('id')})")
    try:
        prof = client.autoload_profile()
    except AvitoApiError as exc:
        _out(f"Настройки Автозагрузки получить не удалось: {exc}")
        return 0
    enabled = bool(prof.get("autoload_enabled"))
    _out(f"Автозагрузка: {'ВКЛЮЧЕНА' if enabled else 'выключена'}")
    for f in prof.get("feeds_data") or []:
        _out(f"  фид «{f.get('feed_name')}»: {f.get('feed_url')}")
    slots = sorted({h for s in (prof.get("schedule") or []) for h in (s.get("time_slots") or [])})
    if slots:
        _out(f"  загрузки по расписанию (часы по Москве): {', '.join(map(str, slots))}")
    if enabled and prof.get("feeds_data"):
        _out("\n[ВНИМАНИЕ] Автозагрузка включена: если в её файле есть цены, очередная загрузка может вернуть их"
             "\nповерх цен из API. До пилота решите: убрать цену из файла или менять её и в файле, и через API.")
    return 0


def cmd_pull_items(cfg, store, args) -> int:
    client = make_client(cfg)
    items = client.list_items()
    path = Path(args.out) if args.out else cfg.path("avito_items")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["item_id", "title", "price", "status", "category", "url"])
        for i in items:
            w.writerow([i.item_id, i.title, "" if i.price is None else i.price, i.status, i.category, i.url])
    by_status: dict[str, int] = {}
    for i in items:
        by_status[i.status] = by_status.get(i.status, 0) + 1
    _out(f"Объявлений: {len(items)} ({', '.join(f'{k} {v}' for k, v in sorted(by_status.items()))})")
    _out(f"Сохранено: {path}")

    cat_path = cfg.path("catalog")
    if cat_path.exists():
        catalog = load_catalog(cat_path)
        found, missing = resolve_item_ids(client, catalog)
        known = {i.item_id for i in items}
        not_listed = [aid for aid, iid in found.items() if iid not in known]
        _out(f"Каталог: {len(catalog)} позиций, связано с Авито {len(found)}, без номера {len(missing)}"
             f", номер не найден среди объявлений {len(not_listed)}")
        if missing:
            _out("  Без номера (заполните колонку item_id в каталоге): " + ", ".join(missing[:20]))
    return 0


def cmd_init_state_api(cfg, store, args) -> int:
    client = make_client(cfg)
    catalog = load_catalog(cfg.path("catalog"))
    found, missing = resolve_item_ids(client, catalog)
    live = _live_prices(client)
    prices = {aid: live[iid] for aid, iid in found.items() if live.get(iid) is not None}
    store.replace_published(prices)
    _out(f"Состояние заполнено из Avito API: {len(prices)} объявлений с ценой.")
    if missing:
        _out(f"Без номера на Авито: {len(missing)} ({', '.join(missing[:20])})")
    return 0


def cmd_apply_api(cfg, store, plan, args) -> int:
    run_id = store.start_run("apply-api", "confirm" if args.confirm else "dry-run")
    try:
        guardrails.check_batch([ln.decision for ln in plan.lines], cfg.guardrails)
    except guardrails.BatchBlocked as exc:
        store.record(run_id, [ln.as_row() for ln in plan.lines])
        store.finish_run(run_id, "batch_blocked", str(exc))
        _err(f"[СТОП] {exc}")
        return 6

    candidates = []
    for ln in plan.lines:
        st = ln.decision.status
        if st == guardrails.APPLY or (st == guardrails.HOLD and store.is_approved(ln.item.avito_id, ln.new_price)):
            candidates.append(ln)
    if args.ids:
        wanted = set(args.ids)
        candidates = [ln for ln in candidates if ln.item.avito_id in wanted]
    limit = args.limit if args.limit is not None else int(cfg.raw["avito"]["default_limit"])

    client = make_client(cfg)
    found, missing = resolve_item_ids(client, [ln.item for ln in candidates])
    live = _live_prices(client) if candidates else {}

    ready, problems = [], []
    for ln in candidates:
        aid = ln.item.avito_id
        if aid not in found:
            problems.append((aid, "нет номера объявления на Авито (колонка item_id)"))
            continue
        iid = found[aid]
        if iid not in live:
            problems.append((aid, f"объявление {iid} не найдено в аккаунте"))
            continue
        cur = live[iid]
        if ln.old_price is not None and cur is not None and to_avito_price(cur) != to_avito_price(ln.old_price):
            problems.append((aid, f"на Авито сейчас {_money(cur)}, а не {_money(ln.old_price)}: цену меняли вручную,"
                                  " выполните init-state --from-api"))
            continue
        ready.append((ln, iid, cur))
    skipped_by_limit = max(0, len(ready) - limit)
    ready = ready[:limit]

    _out(f"{'Отправим' if args.confirm else 'Холостой прогон, отправили бы'}: {len(ready)} цен"
         + (f" (ещё {skipped_by_limit} ждут: --limit)" if skipped_by_limit else ""))
    for ln, iid, cur in ready:
        _out(f"  {ln.item.avito_id:<14} #{iid:<12} {_money(cur):>12} → {_money(to_avito_price(ln.new_price)):>12}")
    for aid, why in problems:
        _out(f"  [ПРОПУСК] {aid}: {why}")

    if not args.confirm:
        store.record(run_id, [ln.as_row() for ln in plan.lines])
        store.finish_run(run_id, "dry_run")
        if ready:
            _out("\nНа Авито ничего не изменено. Чтобы отправить эти цены: apply --via api --confirm"
                 + (f" --limit {limit}" if args.limit is not None else ""))
        return 0

    published: dict[str, Decimal] = {}
    for ln, iid, cur in ready:
        try:
            client.update_price(iid, ln.new_price)
        except AvitoApiError as exc:
            store.add_api_change(run_id, ln.item.avito_id, iid, cur, ln.new_price, False, str(exc))
            _err(f"  [ОШИБКА] {ln.item.avito_id} #{iid}: {exc}")
            continue
        store.add_api_change(run_id, ln.item.avito_id, iid, cur, ln.new_price, True)
        published[ln.item.avito_id] = Decimal(to_avito_price(ln.new_price))
        if ln.decision.status == guardrails.HOLD:
            store.mark_approval_used(ln.item.avito_id, ln.new_price)

    if published and not args.no_verify:
        after = _live_prices(client)
        for ln, iid, _ in ready:
            aid = ln.item.avito_id
            if aid in published and after.get(iid) is not None and to_avito_price(after[iid]) != published[aid]:
                _out(f"  [ВНИМАНИЕ] {aid}: Авито пока показывает {_money(after[iid])}, проверьте позже")

    store.set_published(published)
    rows = []
    for ln in plan.lines:
        r = ln.as_row()
        r["published"] = ln.item.avito_id in published
        rows.append(r)
    store.record(run_id, rows)
    failed = len(ready) - len(published)
    store.finish_run(run_id, "ok" if not failed else "partial", f"sent={len(published)} failed={failed}")
    _out(f"\nИзменено цен на Авито: {len(published)}, ошибок {failed}. Откат: rollback --via api --confirm")
    notify.send(f"Переоценка через API: изменено {len(published)}, ошибок {failed}", cfg.raw["notify"]["channel"])
    return 0 if not failed else EXIT_API


def cmd_rollback_api(cfg, store, args) -> int:
    run_id = args.run or store.last_run_with_api_changes("apply-api")
    if not run_id:
        _err("Нет прогонов apply --via api с изменёнными ценами, откатывать нечего.")
        return EXIT_CONFIG
    changes = [c for c in store.api_changes(run_id) if c["ok"] and c["old_price"] is not None]
    if not changes:
        _out(f"В прогоне {run_id} нет изменённых цен.")
        return 0
    _out(f"{'Возвращаем' if args.confirm else 'Холостой прогон, вернули бы'} цены прогона {run_id}: {len(changes)}")
    for c in changes:
        _out(f"  {c['avito_id']:<14} #{c['item_id']:<12} {_money(c['new_price']):>12} → {_money(c['old_price']):>12}")
    if not args.confirm:
        _out("\nНа Авито ничего не изменено. Чтобы вернуть цены: rollback --via api --confirm")
        return 0
    client = make_client(cfg)
    new_run = store.start_run("rollback-api", f"run={run_id}")
    restored: dict[str, Decimal] = {}
    for c in changes:
        old = Decimal(c["old_price"])
        try:
            client.update_price(int(c["item_id"]), old)
        except AvitoApiError as exc:
            store.add_api_change(new_run, c["avito_id"], c["item_id"], Decimal(c["new_price"]), old, False, str(exc))
            _err(f"  [ОШИБКА] {c['avito_id']}: {exc}")
            continue
        store.add_api_change(new_run, c["avito_id"], c["item_id"], Decimal(c["new_price"]), old, True)
        restored[c["avito_id"]] = old
    store.set_published(restored)
    failed = len(changes) - len(restored)
    store.finish_run(new_run, "ok" if not failed else "partial", f"restored={len(restored)}")
    _out(f"Возвращено цен: {len(restored)}, ошибок {failed}.")
    return 0 if not failed else EXIT_API
