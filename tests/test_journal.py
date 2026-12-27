"""python/journal and node/journal: the same read-only trade journal summary, on both."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Run
from mock_brokersocket import ACCOUNT, KEY, MockBrokersocket
from mock_journal import (
    HOSTED_EA_TRADE,
    journal_trade,
)

EXAMPLES = ["python/journal/journal.py", "node/journal/journal.ts"]


@pytest.fixture(params=EXAMPLES)
def journal(request: pytest.FixtureRequest, run: Callable[..., Run]) -> Callable[[], Run]:
    example: str = request.param
    return lambda: run(example)


def assert_only_read(mock: MockBrokersocket) -> None:
    """The trades, statistics, playbooks and tags, in that order, and nothing else."""
    assert [(call.method, call.path) for call in mock.calls] == [
        ("GET", "/v1/journal/trades"),
        ("GET", "/v1/journal/stats"),
        ("GET", "/v1/journal/playbooks"),
        ("GET", "/v1/journal/tags"),
    ]
    assert all(call.status == 200 for call in mock.calls)
    trades_call, stats_call, playbooks_call, tags_call = mock.calls
    assert trades_call.query == {"account": ACCOUNT, "per_page": "10"}
    assert stats_call.query == {"account": ACCOUNT}
    assert playbooks_call.query == {}
    assert tags_call.query == {}


def assert_no_placeholders(output: str) -> None:
    for token in ("None", "null", "NaN", "undefined"):
        assert token not in output


def test_prints_trades_stats_playbooks_and_tags_without_changing_anything(
    mock: MockBrokersocket, journal: Callable[[], Run]
) -> None:
    result = journal()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert f"Trades: {len(mock.broker.journal_trades)}" in result.stdout
    for trade in mock.broker.journal_trades:
        r = "R not known" if trade["r"] is None else f"R {trade['r']:.2f}"
        review = "reviewed" if trade["reviewed"] else "not reviewed"
        assert (
            f"{trade['id']} {trade['symbol']} {trade['side']} {trade['volume']:.2f} lots, "
            f"net {trade['net']:.2f} {trade['currency']}, {r}, {review}"
        ) in result.stdout
    assert "Closed trades: 3" in result.stdout
    assert "Win rate: 66.7%" in result.stdout
    assert "Net: 79.40 USD" in result.stdout
    assert "Profit factor: 4.66" in result.stdout
    assert "Average R: 0.65" in result.stdout
    assert "Total R: 1.31" in result.stdout
    assert f"Playbooks: {len(mock.broker.journal_playbooks)}" in result.stdout
    for book in mock.broker.journal_playbooks:
        assert f'{book["id"]} "{book["name"]}"' in result.stdout
        for check in book["checks"]:
            assert f"      - {check['label']}" in result.stdout
    assert "All trades: 1 closed, win rate 100.0%, net 71.80 USD" in result.stdout
    assert "Followed every check: 1 closed, win rate 100.0%, net 71.80 USD" in result.stdout
    assert f"Tags: {len(mock.broker.journal_tags)}" in result.stdout
    for tag in mock.broker.journal_tags:
        assert f"{tag['id']} {tag['name']} ({tag['kind']})" in result.stdout
    assert KEY not in result.output
    assert_no_placeholders(result.output)


def test_says_when_the_account_has_no_trades(
    mock: MockBrokersocket, journal: Callable[[], Run]
) -> None:
    mock.broker.journal_trades = []

    result = journal()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert "Trades: 0" in result.stdout
    assert "Closed trades: 0" in result.stdout
    assert "Win rate: not known" in result.stdout
    assert "Profit factor: not known" in result.stdout
    assert "Average R: not known" in result.stdout
    assert "Total R: not known" in result.stdout
    assert "Broke a check: 0 closed, win rate not known" in result.stdout
    assert KEY not in result.output
    assert_no_placeholders(result.output)


def test_money_across_currencies_and_a_trade_without_r_are_not_known(
    mock: MockBrokersocket, journal: Callable[[], Run]
) -> None:
    mock.broker.journal_trades.append(journal_trade(ACCOUNT, "jt_euros", currency="EUR"))

    result = journal()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert "Net: not known" in result.stdout
    assert "Profit factor: not known" in result.stdout
    assert "jt_euros XAUUSD long 0.10 lots, net 71.80 EUR, R 2.39, not reviewed" in result.stdout
    assert (
        f"{HOSTED_EA_TRADE} EURUSD long 0.10 lots, net 29.30 USD, R not known, not reviewed"
        in result.stdout
    )
    assert KEY not in result.output
    assert_no_placeholders(result.output)


def test_both_languages_print_the_same_text(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    python = run(EXAMPLES[0])
    node = run(EXAMPLES[1])

    assert python.code == node.code == 0
    assert python.stdout == node.stdout
    assert python.stderr == node.stderr == ""
