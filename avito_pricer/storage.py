"""Состояние и аудит в SQLite.

Отвечает на вопрос «почему цена такая» с точностью до курса, даты и правила
округления. Интерфейс намеренно простой: при переходе на PostgreSQL
переписывается только этот модуль.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS published (
    avito_id TEXT PRIMARY KEY,
    price TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    avito_id TEXT NOT NULL,
    sku TEXT, supplier TEXT, currency TEXT,
    base_price TEXT, rate TEXT, rate_date TEXT,
    markup_pct TEXT, rounding TEXT,
    old_price TEXT, new_price TEXT,
    status TEXT NOT NULL, reason TEXT,
    published INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS approvals (
    avito_id TEXT NOT NULL,
    price TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (avito_id, price)
);
CREATE TABLE IF NOT EXISTS api_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    avito_id TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    old_price TEXT,
    new_price TEXT NOT NULL,
    ok INTEGER NOT NULL,
    error TEXT DEFAULT '',
    at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _s(v) -> str | None:
    return None if v is None else str(v)


class Storage:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # --- опубликованные цены ------------------------------------------
    def published_prices(self) -> dict[str, Decimal]:
        rows = self.db.execute("SELECT avito_id, price FROM published").fetchall()
        return {r["avito_id"]: Decimal(r["price"]) for r in rows}

    def set_published(self, prices: dict[str, Decimal]) -> None:
        now = _now()
        self.db.executemany(
            "INSERT INTO published(avito_id, price, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(avito_id) DO UPDATE SET price=excluded.price, updated_at=excluded.updated_at",
            [(k, str(v), now) for k, v in prices.items()],
        )
        self.db.commit()

    def replace_published(self, prices: dict[str, Decimal]) -> None:
        self.db.execute("DELETE FROM published")
        self.set_published(prices)

    # --- прогоны ------------------------------------------------------
    def start_run(self, mode: str, note: str = "") -> int:
        cur = self.db.execute(
            "INSERT INTO runs(started_at, mode, status, note) VALUES(?,?,?,?)", (_now(), mode, "started", note)
        )
        self.db.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, note: str = "") -> None:
        self.db.execute("UPDATE runs SET status=?, note=? WHERE id=?", (status, note, run_id))
        self.db.commit()

    def record(self, run_id: int, rows: list[dict]) -> None:
        self.db.executemany(
            "INSERT INTO price_history(run_id, avito_id, sku, supplier, currency, base_price, rate, rate_date,"
            " markup_pct, rounding, old_price, new_price, status, reason, published)"
            " VALUES(:run_id,:avito_id,:sku,:supplier,:currency,:base_price,:rate,:rate_date,"
            " :markup_pct,:rounding,:old_price,:new_price,:status,:reason,:published)",
            [{**{k: _s(v) for k, v in r.items()}, "run_id": run_id, "published": int(bool(r.get("published")))}
             for r in rows],
        )
        self.db.commit()

    def history(self, avito_id: str, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT h.*, r.started_at, r.mode FROM price_history h JOIN runs r ON r.id = h.run_id "
            "WHERE h.avito_id=? ORDER BY h.id DESC LIMIT ?",
            (avito_id, limit),
        ).fetchall()

    # --- подтверждения HOLD ---------------------------------------------
    def approve(self, avito_id: str, price: Decimal) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO approvals(avito_id, price, approved_at, used) VALUES(?,?,?,0)",
            (avito_id, str(price), _now()),
        )
        self.db.commit()

    def is_approved(self, avito_id: str, price: Decimal) -> bool:
        row = self.db.execute(
            "SELECT 1 FROM approvals WHERE avito_id=? AND price=? AND used=0", (avito_id, str(price))
        ).fetchone()
        return row is not None

    def mark_approval_used(self, avito_id: str, price: Decimal) -> None:
        self.db.execute("UPDATE approvals SET used=1 WHERE avito_id=? AND price=?", (avito_id, str(price)))
        self.db.commit()

    # --- правки цен через Avito API ---------------------------------------
    def add_api_change(self, run_id: int, avito_id: str, item_id: int, old_price: Decimal | None,
                       new_price: Decimal, ok: bool, error: str = "") -> None:
        self.db.execute(
            "INSERT INTO api_changes(run_id, avito_id, item_id, old_price, new_price, ok, error, at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (run_id, avito_id, int(item_id), _s(old_price), str(new_price), int(ok), error, _now()),
        )
        self.db.commit()

    def api_changes(self, run_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM api_changes WHERE run_id=? ORDER BY id", (run_id,)).fetchall()

    def last_run_with_api_changes(self, mode: str) -> int | None:
        """Последний прогон этого режима, в котором через API реально изменилась хотя бы одна цена."""
        row = self.db.execute(
            "SELECT r.id FROM runs r WHERE r.mode=? AND r.status IN ('ok','partial') AND EXISTS"
            " (SELECT 1 FROM api_changes c WHERE c.run_id=r.id AND c.ok=1) ORDER BY r.id DESC LIMIT 1", (mode,)
        ).fetchone()
        return int(row["id"]) if row else None

    def last_holds(self) -> list[sqlite3.Row]:
        """HOLD-позиции последнего прогона plan/apply."""
        row = self.db.execute(
            "SELECT id FROM runs WHERE mode IN ('plan','apply','apply-api') AND status != 'started' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return []
        return self.db.execute(
            "SELECT * FROM price_history WHERE run_id=? AND status='HOLD' ORDER BY avito_id", (row["id"],)
        ).fetchall()
