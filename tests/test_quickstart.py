"""python/quickstart and node/quickstart: the same behaviour, checked on both."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from conftest import Run, Running
from mock_brokersocket import ACCOUNT, KEY, PLATFORM_FILLING_MODES, MockBrokersocket, symbol_spec
from safety import check_trades

MAGIC = 4021
EXAMPLES = ["python/quickstart/quickstart.py", "node/quickstart/quickstart.ts"]
PLATFORMS = list(PLATFORM_FILLING_MODES)

Runner = Callable[..., Run]


@pytest.fixture(params=EXAMPLES)
def quickstart(request: pytest.FixtureRequest, run: Runner) -> Callable[..., Run]:
    example: str = request.param
    return lambda **env: run(example, **env)


def test_buys_the_minimum_and_closes_only_its_own_position(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    mock.broker.symbols["EURUSD"] = symbol_spec(filling_modes=["boc", "ioc"], volume_min=0.02)
    someone_elses = {
        "comment": "",
        "identifier": 7001,
        "magic": 0,
        "price_open": 1.08,
        "sl": 0,
        "symbol": "EURUSD",
        "ticket": 7001,
        "time_msc": 1794067801211,
        "tp": 0,
        "type": "buy",
        "volume": 0.5,
    }
    mock.broker.positions.append(someone_elses)

    result = quickstart()

    assert result.code == 0, result.output
    assert "Filled: deal" in result.stdout
    assert "Closed position" in result.stdout
    check_trades(mock, MAGIC)
    place, close = mock.trades()
    # On MT5 both leave the filling mode out: the API picks the symbol's, and says which.
    assert "type_filling" not in place.body and "type_filling" not in close.body
    assert place.answer["sent"]["type_filling"] == close.answer["sent"]["type_filling"] == "ioc"
    assert result.stdout.count("(filling ioc)") == 2
    assert close.path.endswith(f"/positions/{place.answer['result']['order']}/close")
    assert mock.broker.positions == [someone_elses]
    assert "Realised: profit 0.12, commission -0.07, swap 0, fee 0 USD" in result.stdout


@pytest.mark.parametrize("trade_mode", ["real", "contest", None])
def test_refuses_any_account_that_isnt_demo(
    mock: MockBrokersocket, quickstart: Callable[..., Run], trade_mode: str | None
) -> None:
    mock.broker.account["trade_mode"] = trade_mode

    result = quickstart()

    assert result.code != 0
    assert "only on demo accounts" in result.stderr
    assert mock.trades() == []


@pytest.mark.parametrize("filling_modes", [["boc"], []])
def test_on_mt5_a_symbol_with_no_filling_mode_to_pick_is_refused_and_nothing_sent(
    mock: MockBrokersocket, quickstart: Callable[..., Run], filling_modes: list[str]
) -> None:
    # Market execution allowing neither fok nor ioc: the API has no mode to pick for the order.
    mock.broker.symbols["EURUSD"] = symbol_spec(filling_modes=filling_modes)

    result = quickstart()

    assert result.code != 0
    assert "filling_unavailable" in result.stderr
    check_trades(mock, MAGIC)
    [place] = mock.trades()
    assert place.status == 422 and "type_filling" not in place.body
    assert mock.broker.requests == {} and mock.broker.positions == []


@pytest.mark.parametrize(
    ("realised", "says"),
    [
        ("pending", "Realised: pending, the broker hasn't reported all of its deals yet"),
        ("unknown", "Realised: unknown, its deals can't be told apart yet"),
    ],
)
def test_says_when_what_a_close_realised_isnt_known_yet(
    mock: MockBrokersocket, quickstart: Callable[..., Run], realised: str, says: str
) -> None:
    mock.broker.realised = realised

    result = quickstart()

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    _, close = mock.trades()
    assert f"{says}. Look up {close.answer['request']} later" in result.stdout
    assert "Realised: profit" not in result.stdout  # no amounts, and never 0 in their place


def test_a_close_that_waited_shows_what_it_realised_once_settled(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    mock.broker.plan = ["fill", "pending"]  # the close has no answer at first

    result = quickstart()

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    _, close = mock.trades()
    assert close.answer["realised"] == {"status": "pending", "deals": []}
    assert "Realised: profit 0.12, commission -0.07, swap 0, fee 0 USD" in result.stdout


@pytest.mark.parametrize(
    ("platform", "filling"),
    [("mt4", None), ("ctrader", "ioc")],  # MT4 has no filling modes; cTrader fills ioc only
)
def test_trades_mt4_and_ctrader_accounts_by_their_own_rules(
    mock: MockBrokersocket, quickstart: Callable[..., Run], platform: str, filling: str | None
) -> None:
    mock.broker.use_platform(platform)

    result = quickstart()

    assert result.code == 0, result.output
    assert "Filled: deal" in result.stdout
    assert "Closed position" in result.stdout
    check_trades(mock, MAGIC)
    place, close = mock.trades()
    assert place.body.get("type_filling") == close.body.get("type_filling") == filling
    # A cTrader position has its own id, not its order's ticket: the close is for that id.
    [opened] = [d["position"] for d in mock.broker.deals if d["entry"] == "in"]
    assert close.path.endswith(f"/positions/{opened}/close")
    assert mock.broker.positions == []


def test_on_ctrader_a_fill_without_its_position_closes_nothing(
    mock: MockBrokersocket, quickstart: Callable[..., Run], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cTrader position's id isn't its order's ticket, so the order's ticket can't stand in.
    mock.broker.use_platform("ctrader")
    place = MockBrokersocket._place

    def place_without_position(self: MockBrokersocket, call: Any) -> Any:
        request, effects = answer = place(self, call)
        assert isinstance(request, dict), answer  # filled, not refused
        request["result"]["position"] = 0
        return request, effects

    monkeypatch.setattr(MockBrokersocket, "_place", place_without_position)

    result = quickstart()

    assert result.code != 0
    assert "Check the account's open positions" in result.stderr
    check_trades(mock, MAGIC)
    assert len(mock.trades()) == 1  # the buy; no close
    assert len(mock.broker.positions) == 1


def test_waits_for_a_pending_order_then_closes_it(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    mock.broker.plan = ["pending"]

    result = quickstart()

    assert result.code == 0, result.output
    assert "waiting" in result.stdout
    assert "Closed position" in result.stdout
    check_trades(mock, MAGIC)
    order_id = mock.trades()[0].answer["request"]
    lookups = mock.calls_to("GET", f"/requests/{order_id}")
    assert len(lookups) >= 2
    # Nothing else was sent while the order was pending.
    assert mock.calls.index(lookups[-1]) < mock.calls.index(mock.trades()[1])


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_rejected_order_closes_nothing(
    mock: MockBrokersocket, quickstart: Callable[..., Run], platform: str
) -> None:
    mock.broker.use_platform(platform)
    mock.broker.plan = ["reject"]

    result = quickstart()

    assert result.code == 0, result.output
    assert "TRADE_RETCODE_MARKET_CLOSED" in result.stdout
    check_trades(mock, MAGIC)
    [place] = mock.trades()
    assert place.answer["message"] in result.stdout  # MT4's or cTrader's own error, on those


def test_a_lost_answer_keeps_the_key_and_blocks_the_next_run(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    mock.broker.plan = ["lost"]

    first = quickstart()

    assert first.code != 0
    assert "may have executed" in first.stderr
    check_trades(mock, MAGIC)
    keys = {call.key for call in mock.trades()}
    assert len(mock.trades()) == 3 and len(keys) == 1  # the client's retries, one key

    mock.broker.plan = []
    second = quickstart()

    assert second.code != 0
    assert "may have executed" in second.stderr
    assert len(mock.trades()) == 3  # nothing more sent


def test_sends_a_price_where_the_symbol_executes_on_request(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    mock.broker.symbols["EURUSD"] = symbol_spec(execution="instant", filling_modes=["fok"])
    mock.broker.prices["EURUSD"] = [(1.0841, 1.08412), (1.0845, 1.08452)]

    result = quickstart()

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    place, close = mock.trades()
    assert place.body["price"] == 1.08412 and place.body["deviation"] > 0
    assert close.body["price"] == 1.0845
    assert place.answer["sent"]["type_filling"] == close.answer["sent"]["type_filling"] == "fok"


def test_refuses_a_netting_account(mock: MockBrokersocket, quickstart: Callable[..., Run]) -> None:
    mock.broker.account["margin_mode"] = "netting"

    result = quickstart()

    assert result.code != 0
    assert "only hedging accounts" in result.stderr
    assert mock.trades() == []


def test_finds_an_order_whose_answer_was_lost_with_the_same_key(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    mock.broker.plan = ["executed_then_lost"]

    result = quickstart()

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    first, retry, close = mock.trades()
    assert first.status == 503 and retry.status == 200
    assert (retry.key, retry.body) == (first.key, first.body)
    assert close.path.endswith(f"/positions/{retry.answer['result']['order']}/close")
    assert mock.broker.positions == []


@pytest.mark.parametrize("platform", PLATFORMS)
def test_closes_what_a_partial_fill_opened(
    mock: MockBrokersocket, quickstart: Callable[..., Run], platform: str
) -> None:
    mock.broker.symbols["EURUSD"] = symbol_spec(volume_min=0.02, volume_step=0.01)
    mock.broker.use_platform(platform)
    mock.broker.plan = ["partial"]

    result = quickstart()

    assert result.code == 0, result.output
    check_trades(mock, MAGIC)
    _, close = mock.trades()
    assert close.body["volume"] == 0.01
    assert mock.broker.positions == []


@pytest.mark.parametrize("platform", ["mt5", "ctrader"])
def test_says_so_when_a_close_only_partly_fills(
    mock: MockBrokersocket, quickstart: Callable[..., Run], platform: str
) -> None:
    # What is left keeps its ticket on MT5 and cTrader (MT4's case is below).
    mock.broker.symbols["EURUSD"] = symbol_spec(volume_min=0.02, volume_step=0.01)
    mock.broker.use_platform(platform)
    mock.broker.plan = ["fill", "partial"]

    result = quickstart()

    assert result.code != 0
    assert "only partly closed: 0.01 left" in result.stderr
    check_trades(mock, MAGIC)
    _, close = mock.trades()
    [left] = mock.broker.positions
    assert close.path.endswith(f"/positions/{left['ticket']}/close")


def test_says_so_when_a_close_only_partly_fills_on_mt4(
    mock: MockBrokersocket, quickstart: Callable[..., Run]
) -> None:
    # MT4 gives what is left of a partly closed position a new ticket.
    mock.broker.symbols["EURUSD"] = symbol_spec(volume_min=0.02)
    mock.broker.use_platform("mt4")
    mock.broker.plan = ["fill", "partial"]

    result = quickstart()

    assert result.code != 0
    assert "only partly closed: 0.01 left" in result.stderr
    check_trades(mock, MAGIC)
    place, close = mock.trades()
    assert "type_filling" not in place.body
    assert "type_filling" not in close.body
    [left] = mock.broker.positions
    assert close.answer["result"]["remainder_ticket"] == left["ticket"]
    assert left["ticket"] != left["identifier"] == place.answer["result"]["order"]


def test_an_earlier_runs_position_blocks_a_new_buy(
    mock: MockBrokersocket, quickstart: Callable[..., Run], tmp_path: pathlib.Path
) -> None:
    # An earlier run's buy was pending when it stopped; it fills while this run settles it.
    mock.broker.plan = ["pending_forever"]
    place = httpx.post(
        f"{mock.base_url}/v1/accounts/{ACCOUNT}/orders",
        headers={"Authorization": f"Bearer {KEY}", "Idempotency-Key": "earlier-run-key-0001"},
        json={
            "symbol": "EURUSD",
            "type": "buy",
            "volume": 0.01,
            "type_filling": "ioc",
            "magic": MAGIC,
        },
    )
    assert place.status_code == 202
    request_id = place.json()["request"]
    mock.broker.plan = []
    mock.broker.settles_after[request_id] = 1
    journal = tmp_path / "quickstart-journal.jsonl"
    entries = [
        {"key": "earlier-run-key-0001", "intent": "buy 0.01 EURUSD"},
        {"key": "earlier-run-key-0001", "request": request_id, "state": "pending", "final": False},
    ]
    journal.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    mock.calls.clear()

    result = quickstart()

    assert result.code != 0
    assert f"An earlier trade settled: {request_id} completed" in result.stdout
    assert "An earlier run left" in result.stderr
    assert mock.trades() == []
    assert len(mock.broker.positions) == 1  # left for the owner to look at, not closed blindly


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"trade_mode": "real"}, "only on demo accounts"),
        ({"login": 5058427999, "server": "ExampleBroker-Live"}, "login or server changed"),
    ],
)
def test_reads_the_account_again_before_closing(
    mock: MockBrokersocket, quickstart: Callable[..., Run], change: dict[str, Any], says: str
) -> None:
    mock.broker.plan = ["pending"]
    # Read at the start and before the buy; it changes while the buy is pending.
    mock.broker.account_changes_after = (2, change)

    result = quickstart()

    assert result.code != 0
    assert says in result.stderr
    check_trades(mock, MAGIC)
    assert len(mock.trades()) == 1  # the buy, on the demo account; no close on the changed one


@pytest.mark.parametrize(
    ("first_example", "second_example"),
    [(first, second) for first in EXAMPLES for second in EXAMPLES],
    ids=lambda path: path.split("/")[0],
)
def test_one_run_at_a_time_per_journal_in_either_language(
    mock: MockBrokersocket,
    run: Runner,
    start: Callable[..., Running],
    first_example: str,
    second_example: str,
) -> None:
    mock.broker.plan = ["pending_forever"]
    first = start(first_example)
    first.wait_for("waiting")  # it holds the journal, and its buy is pending

    blocked = run(second_example)

    assert blocked.code != 0
    assert "Another run of the quickstart" in blocked.stderr
    assert len(mock.trades()) == 1

    stopped = first.interrupt()
    assert "May still execute: buy" in stopped.stderr
    [buy] = mock.trades()
    mock.broker.settles_after[buy.answer["request"]] = 1

    after = run(second_example)  # the journal is free, with the first run's buy in it

    assert f"An earlier trade settled: {buy.answer['request']} completed" in after.stdout
    assert "An earlier run left" in after.stderr  # its position is there: nothing more is sent
    assert len(mock.trades()) == 1


@pytest.mark.parametrize("example", EXAMPLES)
def test_a_plain_kill_frees_the_journal(
    mock: MockBrokersocket, start: Callable[..., Running], tmp_path: pathlib.Path, example: str
) -> None:
    mock.broker.plan = ["pending_forever"]
    running = start(example)
    running.wait_for("waiting")
    assert (tmp_path / "quickstart-journal.lock").exists()

    running.process.terminate()
    running.process.wait(15)

    assert not (tmp_path / "quickstart-journal.lock").exists()
    assert "request" in (tmp_path / "quickstart-journal.jsonl").read_text()  # still open there
