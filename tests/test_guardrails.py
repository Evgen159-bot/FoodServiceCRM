from decimal import Decimal as D

import pytest

from avito_pricer.config import DEFAULTS
from avito_pricer.guardrails import APPLY, BLOCK, HOLD, SKIP, BatchBlocked, Decision, check_batch, evaluate

LIMITS = DEFAULTS["guardrails"]


@pytest.mark.parametrize(
    "old,new,status",
    [
        (100000, 100500, SKIP),    # 0.5%
        (100000, 101000, APPLY),   # ровно 1% — уже не SKIP
        (100000, 110000, APPLY),
        (100000, 114999, APPLY),
        (100000, 115000, HOLD),    # ровно 15%
        (100000, 80000, HOLD),     # падение тоже
        (100000, 150000, BLOCK),   # ровно 50%
        (100000, 40000, BLOCK),
        (100000, 500, BLOCK),      # ниже min_price_rub
        (100000, 30_000_000, BLOCK),
    ],
)
def test_statuses(old, new, status):
    assert evaluate(D(old), D(new), LIMITS).status == status


def test_no_old_price_goes_to_hold():
    assert evaluate(None, D(50000), LIMITS).status == HOLD


def test_batch_guard_stops_mass_block():
    ds = [Decision(BLOCK, None, "")] * 3 + [Decision(APPLY, None, "")] * 7
    with pytest.raises(BatchBlocked):
        check_batch(ds, LIMITS)


def test_batch_guard_allows_few_blocks():
    ds = [Decision(BLOCK, None, "")] + [Decision(APPLY, None, "")] * 9
    check_batch(ds, LIMITS)
