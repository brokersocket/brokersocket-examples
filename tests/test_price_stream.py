"""python/price-stream and node/price-stream: the same read-only price stream, checked on both.

The mock opens a real WebSocket and sends what each test scripts after the `connected` message:
wire events, then a close code."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest
from conftest import Run, Running
from mock_brokersocket import ACCOUNT, KEY, PRICE_STREAM_PATH, MockBrokersocket, symbol_spec

EXAMPLES = ["python/price-stream/price_stream.py", "node/price-stream/price-stream.ts"]
# A name with a character that must be percent-encoded in the query.
INDEX = "US30#"
TIME_MSC = 1794067825114  # 16:10:25.114 on the broker's server clock


def tick(symbol: str, bid: float, ask: float) -> dict[str, Any]:
    return {
        "type": "tick",
        "symbol": symbol,
        "bid": bid,
        "ask": ask,
        "last": 0.0,
        "volume": 0.0,
        "flags": 6,
        "time_msc": TIME_MSC,
    }


def tick_line(symbol: str, bid: float, ask: float) -> str:
    return f"{symbol} bid {bid} ask {ask} at 16:10:25.114 server time"


@pytest.fixture(params=EXAMPLES)
def example(request: pytest.FixtureRequest) -> str:
    return request.param


def assert_only_streamed(mock: MockBrokersocket, symbols: list[str], opened: int = 1) -> None:
    """Only the stream, opened with the key in its header and the symbols in its query, and never
    a change sent on it: the example reads and trades nothing."""
    assert [(call.method, call.path) for call in mock.calls] == [
        ("GET", PRICE_STREAM_PATH)
    ] * opened
    for call in mock.calls:
        assert call.status == 101, call.answer  # the mock refuses a stream without the key
        assert call.query == {"symbols": ",".join(symbols)}
    assert [stream.symbols for stream in mock.streams] == [symbols] * opened
    assert all(stream.received == [] for stream in mock.streams)


def wait_for_close(mock: MockBrokersocket) -> int | None:
    deadline = time.monotonic() + 5
    while mock.streams[-1].close_code is None and time.monotonic() < deadline:
        time.sleep(0.05)
    return mock.streams[-1].close_code


def test_prints_ticks_and_every_other_event_until_the_stream_closes(
    mock: MockBrokersocket, run: Callable[..., Run], example: str
) -> None:
    mock.broker.symbols[INDEX] = symbol_spec(INDEX)
    mock.broker.account["connected"] = False  # so the stream opens with every name pending
    rate_limited = "A stream takes one change a second."
    mock.broker.stream_scripts = [
        [
            {"type": "status", "connected": True},
            {
                "type": "subscribed",
                "symbols": ["EURUSD", INDEX],
                "pending": [],
                "unknown": ["FAKE"],
            },
            tick("EURUSD", 1.08512, 1.08524),
            tick(INDEX, 44102.5, 44104.5),
            {"type": "status", "connected": False, "reason": "disconnected"},
            {"type": "error", "code": "rate_limited", "message": rate_limited},
            1000,
        ]
    ]

    result = run(example, BROKERSOCKET_SYMBOLS=f"EURUSD,{INDEX},FAKE")

    assert result.code == 0, result.output
    assert_only_streamed(mock, ["EURUSD", INDEX, "FAKE"])
    assert result.stdout.splitlines() == [
        f"Stream open on {ACCOUNT}, broker away",
        f"Watching nothing, waiting for the broker to confirm EURUSD, {INDEX}, FAKE",
        "Broker connected",
        f"Watching EURUSD, {INDEX}. Not at this broker: FAKE (check the account's symbol list)",
        tick_line("EURUSD", 1.08512, 1.08524),
        tick_line(INDEX, 44102.5, 44104.5),
        "Broker away (disconnected): no ticks until it reconnects",
        f"Refused rate_limited: {rate_limited}",
        "The stream closed.",
    ]
    assert KEY not in result.output


def test_ctrl_c_closes_the_stream(
    mock: MockBrokersocket, start: Callable[..., Running], example: str
) -> None:
    mock.broker.stream_scripts = [[tick("EURUSD", 1.08512, 1.08524)]]  # then stays open

    running = start(example)
    running.wait_for(tick_line("EURUSD", 1.08512, 1.08524))
    result = running.interrupt()

    assert result.code == 0, result.output
    assert "The stream closed." in result.stdout
    assert wait_for_close(mock) == 1000, "the example left without closing the stream"
    assert_only_streamed(mock, ["EURUSD"])


def test_keeps_streaming_the_same_symbols_after_the_stream_drops(
    mock: MockBrokersocket, run: Callable[..., Run], example: str
) -> None:
    mock.broker.stream_scripts = [
        [tick("EURUSD", 1.08512, 1.08524), 1012],  # the account's host ended the stream
        [tick("EURUSD", 1.08515, 1.08527), 1000],
    ]

    result = run(example)

    assert result.code == 0, result.output
    assert_only_streamed(mock, ["EURUSD"], opened=2)
    assert result.stdout.count(f"Stream open on {ACCOUNT}, broker connected") == 2
    assert tick_line("EURUSD", 1.08512, 1.08524) in result.stdout
    assert tick_line("EURUSD", 1.08515, 1.08527) in result.stdout


@pytest.mark.parametrize(
    ("close_code", "says"),
    [
        (4001, "The API key was refused, or rolled or revoked while streaming"),
        (4004, "No such account, or it was removed from the workspace"),
    ],
)
def test_stops_for_good_when_the_key_is_rolled_or_the_account_removed(
    mock: MockBrokersocket, run: Callable[..., Run], example: str, close_code: int, says: str
) -> None:
    mock.broker.stream_scripts = [[tick("EURUSD", 1.08512, 1.08524), close_code]]

    result = run(example)

    assert result.code == 1, result.output
    assert says in result.stderr
    assert "The stream closed." not in result.stdout
    assert_only_streamed(mock, ["EURUSD"])  # no reconnect
    assert KEY not in result.output


@pytest.mark.parametrize(
    ("env", "status", "says"),
    [
        (
            {"BROKERSOCKET_API_KEY": "bsk_someoneelses000000000000000000000000000000"},
            401,
            "The API key was refused, or rolled or revoked while streaming",
        ),
        (
            {"BROKERSOCKET_ACCOUNT": "acc_0195f1e2a3b47c8d9e0f1a2b3c4d0000"},
            404,
            "No such account, or it was removed from the workspace",
        ),
    ],
)
def test_stops_when_the_stream_is_refused_before_it_opens(
    mock: MockBrokersocket,
    run: Callable[..., Run],
    example: str,
    env: dict[str, str],
    status: int,
    says: str,
) -> None:
    result = run(example, **env)

    assert result.code == 1, result.output
    assert says in result.stderr
    assert mock.calls, "the example never tried to open the stream"
    assert {(call.path, call.status) for call in mock.calls} == {(mock.calls[0].path, status)}
    assert mock.calls[0].path.endswith("/prices/stream")
    upgrades = [
        call for call in mock.calls if call.headers.get("upgrade", "").lower() == "websocket"
    ]
    probes = len(mock.calls) - len(upgrades)
    if example.endswith(".py"):
        assert len(upgrades) == 1 and probes == 0, mock.calls
    else:
        # Node's own WebSocket may send the upgrade again after a 401, and doesn't say why it was
        # refused, so the SDK asks once more without the upgrade to read the status. Nothing else
        # retries a refusal.
        assert 1 <= len(upgrades) <= 2 and probes <= 1, mock.calls
    assert mock.streams == []
    assert KEY not in result.output
    assert "bsk_someoneelses" not in result.output
