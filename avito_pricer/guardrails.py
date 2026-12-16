"""Защита витрины от неверных цен.

Каждое изменение цены получает статус:
    APPLY — в пределах нормы, публикуется
    SKIP  — изменение меньше порога, не трогаем, чтобы не «дёргать» объявление
    HOLD  — большое изменение, ждёт подтверждения человеком
    BLOCK — аномалия или цена вне допустимых границ, запрещено

batch-guard: если доля BLOCK в прогоне велика (битый прайс, сбой курса),
останавливается весь прогон, а не отдельные позиции.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

APPLY, SKIP, HOLD, BLOCK = "APPLY", "SKIP", "HOLD", "BLOCK"


@dataclass(frozen=True)
class Decision:
    status: str
    change_pct: Decimal | None
    reason: str


class BatchBlocked(Exception):
    pass


def evaluate(old_price: Decimal | None, new_price: Decimal, limits: dict) -> Decision:
    new_price = Decimal(new_price)
    min_price = Decimal(str(limits["min_price_rub"]))
    max_price = Decimal(str(limits["max_price_rub"]))
    skip_pct = Decimal(str(limits["skip_change_pct"]))
    hold_pct = Decimal(str(limits["hold_change_pct"]))
    block_pct = Decimal(str(limits["block_change_pct"]))

    if new_price < min_price or new_price > max_price:
        return Decision(BLOCK, None, f"цена {new_price} вне границ {min_price}–{max_price}")

    if old_price is None or Decimal(old_price) <= 0:
        return Decision(HOLD, None, "нет прежней цены: первая публикация подтверждается вручную")

    old_price = Decimal(old_price)
    change = (new_price - old_price) / old_price * 100
    abs_change = abs(change)
    change_q = change.quantize(Decimal("0.01"))

    if abs_change >= block_pct:
        return Decision(BLOCK, change_q, f"изменение {change_q}% ≥ {block_pct}%")
    if abs_change >= hold_pct:
        return Decision(HOLD, change_q, f"изменение {change_q}% ≥ {hold_pct}%")
    if abs_change < skip_pct:
        return Decision(SKIP, change_q, f"изменение {change_q}% < {skip_pct}%")
    return Decision(APPLY, change_q, f"изменение {change_q}%")


def check_batch(decisions: list[Decision], limits: dict) -> None:
    """Бросает BatchBlocked, если доля BLOCK превышает порог."""
    if not decisions:
        return
    blocked = sum(1 for d in decisions if d.status == BLOCK)
    share = Decimal(blocked) / Decimal(len(decisions)) * 100
    limit = Decimal(str(limits["batch_block_share_pct"]))
    if blocked and share > limit:
        raise BatchBlocked(
            f"Заблокировано {blocked} из {len(decisions)} позиций ({share:.1f}% > {limit}%). "
            "Похоже на битый прайс или ошибку курса. Прогон остановлен целиком."
        )
