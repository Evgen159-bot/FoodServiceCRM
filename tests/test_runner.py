"""Приёмочные сценарии из PLAN.md: полный цикл на демо-данных."""

from decimal import Decimal as D

from avito_pricer.feed import read_feed_prices
from avito_pricer.runner import main

RATES = [
    ["set-rate", "-s", "Росхолод", "--usd", "84"],
    ["set-rate", "-s", "ГРК Смирновъ", "--eur", "97"],
    ["set-rate", "-s", "Современное проф. оборудование", "--cny", "11.5"],
]


def _feed(workdir):
    return read_feed_prices((workdir / "out" / "feed.xml").read_text(encoding="utf-8"))


def test_missing_rate_blocks_run(workdir, capsys):
    assert main(["init-state"]) == 0
    assert main(["plan"]) == 4
    err = capsys.readouterr().err
    assert "set-rate" in err and "Росхолод" in err


def test_full_cycle(workdir, capsys):
    assert main(["init-state"]) == 0
    for cmd in RATES:
        assert main(cmd) == 0
    assert main(["plan", "--csv", "out/plan.csv"]) == 0
    assert (workdir / "out" / "plan.csv").exists()
    assert main(["apply"]) == 0
    first = (workdir / "out" / "feed.xml").read_text(encoding="utf-8")
    assert main(["validate"]) == 0

    # повторный apply без изменений не трогает фид
    assert main(["apply"]) == 0
    assert (workdir / "out" / "feed.xml").read_text(encoding="utf-8") == first


def test_rate_up_5_percent_currency_apply_rub_skip(workdir):
    main(["init-state"])
    for cmd in RATES:
        main(cmd)
    main(["apply"])
    assert main(["holds"]) == 0
    main(["approve", "--all"])
    main(["apply"])
    before = _feed(workdir)
    main(["set-rate", "-s", "Росхолод", "--usd", str(D(84) * D("1.05"))])
    main(["set-rate", "-s", "ГРК Смирновъ", "--eur", str(D(97) * D("1.05"))])
    main(["set-rate", "-s", "Современное проф. оборудование", "--cny", str(D("11.5") * D("1.05"))])
    assert main(["apply"]) == 0
    after = _feed(workdir)
    assert after["RUB-STOL"] == before["RUB-STOL"]  # рублёвая позиция не изменилась
    for aid in ("POL-CM107S", "POL-CM108S", "ABAT-KPEM60", "HIC-VRC1"):
        assert after[aid] > before[aid]


def test_rate_up_20_percent_everything_holds(workdir):
    main(["init-state"])
    for cmd in RATES:
        main(cmd)
    main(["apply"])
    main(["approve", "--all"])
    main(["apply"])
    before = (workdir / "out" / "feed.xml").read_text(encoding="utf-8")
    main(["set-rate", "-s", "Росхолод", "--usd", "100.8"])
    assert main(["apply"]) == 0
    after = (workdir / "out" / "feed.xml").read_text(encoding="utf-8")
    assert after == before  # HOLD ничего не публикует


def test_doubled_rate_trips_batch_guard(workdir):
    main(["init-state"])
    for cmd in RATES:
        main(cmd)
    main(["set-rate", "-s", "Росхолод", "--usd", "168", "--no-check"])
    assert main(["apply"]) == 6
    assert not (workdir / "out" / "feed.xml").exists()


def test_rollback(workdir):
    main(["init-state"])
    for cmd in RATES:
        main(cmd)
    main(["apply"])
    main(["approve", "--all"])
    main(["apply"])
    published = _feed(workdir)
    main(["set-rate", "-s", "Росхолод", "--usd", "86"])
    main(["apply"])
    assert _feed(workdir) != published
    assert main(["rollback"]) == 0
    assert _feed(workdir) == published


def test_stale_rate_blocks(workdir, capsys):
    main(["init-state"])
    main(["set-rate", "-s", "Росхолод", "--usd", "84", "--date", "2020-01-01"])
    main(["set-rate", "-s", "ГРК Смирновъ", "--eur", "97"])
    main(["set-rate", "-s", "Современное проф. оборудование", "--cny", "11.5"])
    assert main(["plan"]) == 5
    assert main(["plan", "--force-stale"]) == 0


def test_build_mode_without_existing_feed(workdir):
    (workdir / "data" / "feed_source.xml").unlink()
    for cmd in RATES:
        main(cmd)
    assert main(["apply"]) == 0           # без прежних цен всё в HOLD, фид пустой
    main(["approve", "--all"])
    assert main(["apply"]) == 0
    assert len(_feed(workdir)) == 5
