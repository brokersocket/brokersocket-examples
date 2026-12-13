"""python/bot-skeleton."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from conftest import Run, Running
from mock_brokersocket import ACCOUNT, KEY, PLATFORM_FILLING_MODES, MockBrokersocket
from safety import check_trades

EXAMPLE = "python/bot-skeleton/bot.py"
MAGIC = 7310
FAST = ("--interval", "0")
CLOSE_ALL = "/positions/close-all"
# Quiet, then a breakout up (buy), then a breakout down (close).
UP_THEN_DOWN = [(1.0840, 1.0841)] * 6 + [(1.0850, 1.0851)] * 3 + [(1.0830, 1.0831)] * 3


def position(ticket: int, magic: int) -> dict[str, Any]:
    return {
        "comment": "",
        "identifier": ticket,
        "magic": magic,
        "price_open": 1.08,
        "sl": 0,
        "symbol": "EURUSD",
        "ticket": ticket,
        "time_msc": 1794067801211,
        "tp": 0,
        "type": "buy",
        "volume": 0.01,
    }


def test_buys_on_the_signal_and_closes_only_its_own_position(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN
    someone_elses = position(7001, magic=0)
    mock.broker.positions.append(someone_elses)

    result = run(EXAMPLE, *FAST, "--steps", str(len(UP_THEN_DOWN)))

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    place, close = mock.trades()
    assert place.body["type"] == "buy"
    assert "/positions/" in close.path
    # On MT5 both leave the filling mode out: the API picks the symbol's.
    assert "type_filling" not in place.body and "type_filling" not in close.body
    assert mock.broker.positions == [someone_elses]
    assert mock.calls_to("POST", "/kill-switch") == mock.calls_to("POST", CLOSE_ALL) == []
    assert "Left as they are: 0 of the bot's positions" in result.stdout
    assert "realised profit 0.12, commission -0.07, swap 0, fee 0 USD" in result.stdout


@pytest.mark.parametrize(
    ("platform", "filling"),
    [("mt4", None), ("ctrader", "ioc")],  # MT4 has no filling modes; cTrader fills ioc only
)
def test_trades_mt4_and_ctrader_accounts_by_their_own_rules(
    mock: MockBrokersocket, run: Callable[..., Run], platform: str, filling: str | None
) -> None:
    mock.broker.use_platform(platform)
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN

    result = run(EXAMPLE, *FAST, "--steps", str(len(UP_THEN_DOWN)))

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    place, close = mock.trades()
    assert place.body.get("type_filling") == close.body.get("type_filling") == filling
    assert mock.broker.positions == []


def test_takes_up_its_own_position_from_an_earlier_run(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = [(1.0840, 1.0841)] * 6 + [(1.0830, 1.0831)]
    mock.broker.positions += [position(7001, magic=0), position(7002, magic=MAGIC)]

    result = run(EXAMPLE, *FAST, "--steps", "7")

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    [close] = mock.trades()
    assert close.path.endswith("/positions/7002/close")


@pytest.mark.parametrize("platform", list(PLATFORM_FILLING_MODES))
def test_the_kill_switch_on_exit_is_only_engaged_when_asked(
    mock: MockBrokersocket, run: Callable[..., Run], platform: str
) -> None:
    mock.broker.use_platform(platform)
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN[:7]

    result = run(EXAMPLE, *FAST, "--steps", "7", "--kill-switch-on-exit")

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    [engage] = mock.calls_to("POST", "/kill-switch")
    assert mock.calls.index(engage) > mock.calls.index(mock.trades()[-1])
    assert "Kill switch engaged" in result.stdout
    assert mock.broker.positions == []
    [swept] = engage.answer["closed"]
    assert f"position {swept['position']}: close completed, realised profit 0.12" in result.stdout


def test_waits_for_a_trade_an_earlier_run_left_pending(
    mock: MockBrokersocket, run: Callable[..., Run], tmp_path: pathlib.Path
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN[:7]
    mock.broker.plan = ["pending_forever"]
    first = run(EXAMPLE, *FAST, "--steps", "7")  # its order never settles while it waits
    assert first.code != 0
    assert "May still execute: buy 0.01 EURUSD" in first.stdout
    [placed] = mock.trades()
    request_id = placed.answer["request"]
    mock.broker.settles_after[request_id] = 1  # settles on the next lookup

    second = run(EXAMPLE, *FAST, "--steps", "1")

    assert second.code == 0, second.output
    assert f"An earlier trade settled: {request_id} completed" in second.stdout
    assert len(mock.trades()) == 1
    check_trades(mock, MAGIC)


def test_refuses_to_trade_while_an_earlier_trade_may_have_executed(
    mock: MockBrokersocket, run: Callable[..., Run], tmp_path: pathlib.Path
) -> None:
    entry = {"key": "4b6f0f7e-2d0e-4c55-9d43-0a1b3b8f5e21", "intent": "buy 0.01 EURUSD"}
    (tmp_path / "bot-journal.jsonl").write_text(json.dumps(entry) + "\n")

    result = run(EXAMPLE, *FAST, "--steps", "20")

    assert result.code != 0
    assert "may have executed" in result.stderr
    assert mock.trades() == []


@pytest.mark.parametrize("on_exit", ["--kill-switch-on-exit", "--flatten-on-exit"])
def test_refuses_an_account_that_isnt_demo(
    mock: MockBrokersocket, run: Callable[..., Run], on_exit: str
) -> None:
    mock.broker.account["trade_mode"] = "real"
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN

    result = run(EXAMPLE, *FAST, "--steps", "20", on_exit)

    assert result.code != 0
    assert mock.trades() == []
    assert mock.calls_to("POST", "/kill-switch") == []


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"trade_mode": "real"}, "not demo"),
        ({"login": 5058427999, "server": "ExampleBroker-Live"}, "login or server changed"),
    ],
)
def test_stops_when_the_account_changes_under_it(
    mock: MockBrokersocket, run: Callable[..., Run], change: dict[str, Any], says: str
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN
    mock.broker.account_changes_after = (1, change)  # after the bot's first read

    result = run(EXAMPLE, *FAST, "--steps", "20", "--kill-switch-on-exit")

    assert result.code != 0
    assert says in result.stderr
    assert mock.trades() == []
    assert mock.calls_to("POST", "/kill-switch") == []
    assert "Not engaging the kill switch" in result.stdout


def test_refuses_a_netting_account(mock: MockBrokersocket, run: Callable[..., Run]) -> None:
    mock.broker.account["margin_mode"] = "netting"
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN

    result = run(EXAMPLE, *FAST, "--steps", "20")

    assert result.code != 0
    assert "only hedging accounts" in result.stderr
    assert mock.trades() == []


def test_one_run_at_a_time_per_journal(
    mock: MockBrokersocket, run: Callable[..., Run], start: Callable[..., Running]
) -> None:
    first = start(EXAMPLE, "--interval", "0.1")
    first.wait_for("Trading 0.01 EURUSD")

    second = run(EXAMPLE, *FAST, "--steps", "20")

    assert second.code != 0
    assert "Another run of the bot" in second.stderr
    assert first.interrupt().code == 0


def test_stops_when_a_buy_is_taken_but_not_filled(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = [(1.0840, 1.0841)] * 6 + [
        (1.0850 + i / 1000, 1.0851) for i in range(6)
    ]
    mock.broker.plan = ["placed"]

    result = run(EXAMPLE, *FAST, "--steps", "12")

    assert result.code != 0
    assert "didn't end as a fill: placed" in result.stderr
    assert len(mock.trades()) == 1
    check_trades(mock, MAGIC)


def test_ctrl_c_while_a_buy_is_pending_says_it_may_still_execute(
    mock: MockBrokersocket, start: Callable[..., Running]
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN[:7]
    mock.broker.plan = ["pending_forever"]
    bot = start(EXAMPLE, *FAST, "--steps", "7", "--kill-switch-on-exit")
    bot.wait_for("buy 0.01 EURUSD: req_")

    stopped = bot.interrupt()

    assert stopped.code != 0
    assert "has no outcome yet: if it fills, the kill switch closes it" in stopped.stdout
    assert "May still execute: buy 0.01 EURUSD" in stopped.stdout
    check_trades(mock, MAGIC)


def test_reads_the_account_again_before_each_close(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = [(1.0840, 1.0841)] * 6 + [(1.0830, 1.0831)]
    mock.broker.positions += [position(7002, magic=MAGIC), position(7003, magic=MAGIC)]
    mock.broker.plan = ["pending"]  # the first close waits, and the account changes meanwhile
    mock.broker.account_changes_after = (2, {"trade_mode": "real"})

    result = run(EXAMPLE, *FAST, "--steps", "7")

    assert result.code != 0
    assert "not demo" in result.stderr
    check_trades(mock, MAGIC)
    [close] = mock.trades()
    assert close.path.endswith("/positions/7002/close")


def test_a_recovered_trade_that_isnt_a_fill_stops_it(
    mock: MockBrokersocket, run: Callable[..., Run], tmp_path: pathlib.Path
) -> None:
    # An earlier run's buy was pending when it stopped. It settles as placed, with an order
    # waiting on the account and no position.
    mock.broker.plan = ["placed+pending_forever"]
    place = httpx.post(
        f"{mock.base_url}/v1/accounts/{ACCOUNT}/orders",
        headers={"Authorization": f"Bearer {KEY}", "Idempotency-Key": "earlier-run-key-0002"},
        json={
            "symbol": "EURUSD",
            "type": "buy",
            "volume": 0.01,
            "type_filling": "ioc",
            "magic": MAGIC,
        },
    )
    request_id = place.json()["request"]
    mock.broker.settles_after[request_id] = 1
    entries = [
        {"key": "earlier-run-key-0002", "intent": "buy 0.01 EURUSD"},
        {"key": "earlier-run-key-0002", "request": request_id, "state": "pending", "final": False},
    ]
    (tmp_path / "bot-journal.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    mock.calls.clear()
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN

    first = run(EXAMPLE, *FAST, "--steps", "20")
    second = run(EXAMPLE, *FAST, "--steps", "20")

    assert first.code != 0 and "ended placed, not a full fill" in first.stderr
    assert second.code != 0 and f"pending order with magic {MAGIC}" in second.stderr
    assert mock.trades() == []
    assert len(mock.broker.orders) == 1  # left for the owner to look at


@pytest.mark.parametrize("kill_switch", [False, True])
def test_still_reports_open_trades_when_the_account_cant_be_read_on_exit(
    mock: MockBrokersocket, start: Callable[..., Running], kill_switch: bool
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN[:7]
    mock.broker.plan = ["pending_forever"]
    flags = ["--kill-switch-on-exit"] if kill_switch else []
    bot = start(EXAMPLE, *FAST, "--steps", "7", *flags)
    bot.wait_for("buy 0.01 EURUSD: req_")
    mock.broker.terminal_running = False

    stopped = bot.interrupt()

    assert stopped.code != 0
    assert "May still execute: buy 0.01 EURUSD" in stopped.stdout
    if kill_switch:
        assert "Engaged, but the terminal didn't answer" in stopped.stdout
    else:
        assert "positions are unknown" in stopped.stdout


def test_a_recovered_partial_close_stops_it(
    mock: MockBrokersocket, run: Callable[..., Run], tmp_path: pathlib.Path
) -> None:
    mock.broker.positions.append(position(7002, magic=MAGIC) | {"volume": 0.02})
    # An earlier run's close was pending when it stopped; it settles having closed half.
    mock.broker.plan = ["partial+pending_forever"]
    close = httpx.post(
        f"{mock.base_url}/v1/accounts/{ACCOUNT}/positions/7002/close",
        headers={"Authorization": f"Bearer {KEY}", "Idempotency-Key": "earlier-run-key-0003"},
        json={"volume": 0.02, "type_filling": "ioc", "magic": MAGIC},
    )
    request_id = close.json()["request"]
    mock.broker.settles_after[request_id] = 1
    entries = [
        {"key": "earlier-run-key-0003", "intent": "close position 7002"},
        {"key": "earlier-run-key-0003", "request": request_id, "state": "pending", "final": False},
    ]
    (tmp_path / "bot-journal.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    mock.calls.clear()
    mock.broker.prices["EURUSD"] = [(1.0840, 1.0841)] * 6 + [(1.0830, 1.0831)]

    result = run(EXAMPLE, *FAST, "--steps", "7")

    assert result.code != 0
    assert "ended partial, not a full fill" in result.stderr
    assert mock.trades() == []
    assert [p["volume"] for p in mock.broker.positions] == [0.01]


def test_wont_trade_while_trading_isnt_allowed_but_the_kill_switch_still_engages(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN
    mock.broker.account_changes_after = (1, {"trade_allowed": False})

    result = run(EXAMPLE, *FAST, "--steps", "20", "--kill-switch-on-exit")

    assert result.code != 0
    assert "isn't ready to trade" in result.stderr
    assert mock.trades() == []
    assert len(mock.calls_to("POST", "/kill-switch")) == 1


def pending_order(ticket: int, magic: int) -> dict[str, Any]:
    return {
        "comment": "",
        "magic": magic,
        "position": 0,
        "price_open": 1.07,
        "sl": 0,
        "symbol": "EURUSD",
        "ticket": ticket,
        "tp": 0,
        "type": "buy_limit",
        "volume_current": 0.01,
        "volume_initial": 0.01,
    }


def journal(folder: pathlib.Path) -> dict[str, dict[str, Any]]:
    """The bot's journal, each key's lines merged as the bot reads them."""
    entries: dict[str, dict[str, Any]] = {}
    file = folder / "bot-journal.jsonl"
    for line in file.read_text().splitlines() if file.exists() else []:
        entry = json.loads(line)
        entries.setdefault(entry["key"], {}).update(entry)
    return entries


def closes_of(mock: MockBrokersocket, ticket: int) -> list[dict[str, Any]]:
    """Every close the account recorded for a position, however it was sent."""
    return [r for r in mock.broker.requests.values() if r["sent"]["position"] == ticket]


def test_flatten_on_exit_cancels_every_order_and_closes_every_position(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN[:7]  # buys, then exits holding it
    mock.broker.positions.append(position(7001, magic=0))
    mock.broker.orders.append(pending_order(7101, magic=0))

    result = run(EXAMPLE, *FAST, "--steps", "7", "--flatten-on-exit")

    assert result.code == 0, result.output
    check_trades(mock, MAGIC, flattens=True)
    [flatten] = mock.calls_to("POST", CLOSE_ALL)
    assert flatten.body == {"cancel_pending": True, "deviation": 20}
    assert mock.calls.index(flatten) > mock.calls.index(mock.trades()[0])
    assert mock.broker.positions == mock.broker.orders == []
    assert "order 7101: cancel completed" in result.stdout
    assert "position 7001: close completed, realised profit 0.12" in result.stdout
    assert "Flat: True. Positions left: 0, pending orders left: 0." in result.stdout
    assert mock.calls_to("POST", "/kill-switch") == []


def test_flatten_sends_the_same_key_again_only_for_what_never_reached_the_broker(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = [(1.0840, 1.0841)]
    mock.broker.positions += [position(7001, magic=0), position(7002, magic=0)]
    mock.broker.orders.append(pending_order(7101, magic=0))
    mock.broker.sweep_failures = 2  # the order's cancellation and the first close

    result = run(EXAMPLE, *FAST, "--steps", "1", "--flatten-on-exit")

    assert result.code == 0, result.output
    check_trades(mock, MAGIC, flattens=True)
    first, again = mock.calls_to("POST", CLOSE_ALL)
    assert (again.key, again.body) == (first.key, first.body)
    assert [r["order"] for r in first.answer["cancel_failed"]] == [7101]
    assert [r["position"] for r in first.answer["failed"]] == [7001]
    assert [c["position"] for c in first.answer["closed"]] == [7002]
    assert "2 never reached the broker: sending the same key again" in result.stdout
    assert again.answer["flat"] and again.answer["failed"] == again.answer["cancel_failed"] == []
    # One close each: the repeat reported 7002's close and sent only 7001's.
    assert len(closes_of(mock, 7001)) == len(closes_of(mock, 7002)) == 1
    assert mock.broker.positions == mock.broker.orders == []


def test_flatten_is_not_flat_while_a_trade_may_still_open_something_and_a_new_key_closes_it(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    mock.broker.prices["EURUSD"] = UP_THEN_DOWN[:7]
    mock.broker.plan = ["pending_forever"]  # the bot's buy never gets an answer while it runs

    first = run(EXAMPLE, *FAST, "--steps", "7", "--flatten-on-exit")

    assert first.code != 0
    check_trades(mock, MAGIC, flattens=True)
    buy, flatten = mock.trades()
    assert flatten.answer["flat"] is False
    assert (flatten.answer["remaining"], flatten.answer["orders_remaining"]) == (0, 0)
    assert buy.answer["request"] in first.stdout  # the message names it
    assert "flatten again: a new key reads the account afresh" in first.stdout
    assert len(mock.calls_to("POST", CLOSE_ALL)) == 1  # it sends no new key by itself
    assert "May still execute: buy 0.01 EURUSD" in first.stdout

    # The buy fills later. The next run's flatten, under a new key, closes what it opened.
    mock.broker.settles_after[buy.answer["request"]] = 1
    second = run(EXAMPLE, *FAST, "--steps", "1", "--flatten-on-exit")

    assert second.code == 0, second.output
    check_trades(mock, MAGIC, flattens=True)
    _, again = mock.calls_to("POST", CLOSE_ALL)
    assert again.key != flatten.key
    opened = mock.broker.requests[buy.answer["request"]]["result"]["order"]
    assert [c["position"] for c in again.answer["closed"]] == [opened]
    assert again.answer["flat"] and mock.broker.positions == []


def test_flatten_and_the_kill_switch_cant_both_be_asked_for(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    result = run(EXAMPLE, *FAST, "--steps", "1", "--flatten-on-exit", "--kill-switch-on-exit")

    assert result.code == 2
    assert "not allowed with argument" in result.stderr
    assert mock.calls == []


def test_wont_flatten_on_top_of_an_earlier_flatten_that_got_no_answer(
    mock: MockBrokersocket, run: Callable[..., Run], tmp_path: pathlib.Path
) -> None:
    mock.broker.positions.append(position(7001, magic=0))
    earlier = {"key": "4b6f0f7e-2d0e-4c55-9d43-0a1b3b8f5e22", "intent": "flatten the account"}
    (tmp_path / "bot-journal.jsonl").write_text(json.dumps(earlier) + "\n")

    result = run(EXAMPLE, *FAST, "--steps", "1", "--flatten-on-exit")

    assert result.code != 0
    assert mock.calls_to("POST", CLOSE_ALL) == mock.trades() == []
    assert [p["ticket"] for p in mock.broker.positions] == [7001]
    assert "Not flattening the account: an earlier run's trade" in result.stdout
    # It says to look at the whole account, and to finish it with the same key and body.
    for words in ("every position, pending order and deal", earlier["key"], "same body"):
        assert words in result.stderr


@pytest.mark.parametrize(
    "change",
    [{"trade_allowed": False}, {"login": 5058427999, "server": "ExampleBroker-Live"}],
)
@pytest.mark.parametrize("reads", [1, 2])  # before the first close-all, or before the retry
def test_flatten_reads_the_account_again_before_each_close_all(
    mock: MockBrokersocket,
    run: Callable[..., Run],
    tmp_path: pathlib.Path,
    change: dict[str, Any],
    reads: int,
) -> None:
    mock.broker.prices["EURUSD"] = [(1.0840, 1.0841)]
    mock.broker.positions += [position(7001, magic=0), position(7002, magic=0)]
    mock.broker.sweep_failures = 1  # the first close never reaches the broker
    mock.broker.account_changes_after = (reads, change)  # the bot's start is the first read

    result = run(EXAMPLE, *FAST, "--steps", "1", "--flatten-on-exit")

    assert result.code != 0
    assert len(mock.calls_to("POST", CLOSE_ALL)) == reads - 1
    assert [p["ticket"] for p in mock.broker.positions] == [7001, 7002][: 3 - reads]
    refusal = "Not flattening the account" if reads == 1 else "Not sending the same key again"
    assert refusal in result.stdout
    # The first call's answer came back: nothing is left looking like a trade without one.
    assert "May still execute" not in result.stdout
    assert all(entry.get("final") for entry in journal(tmp_path).values())
