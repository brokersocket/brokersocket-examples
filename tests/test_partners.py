"""python/partners and node/partners: the same read-only partner summary, on both."""

from __future__ import annotations

import copy
from collections.abc import Callable

import pytest
from brokersocket.types import PartnerAccount
from conftest import Run
from mock_brokersocket import KEY, MockBrokersocket
from mock_partners import PARTNER_KEY, PARTNERS_PATH

EXAMPLES = ["python/partners/partners.py", "node/partners/partners.ts"]
DEFAULT_OUTPUT = (
    "Capacity: 97 of 120 slots used, 23 available\n"
    "  london: active, 64 accounts\n"
    "  new-york: active, 33 accounts\n"
    "\n"
    'MT5 servers matching "ICMarketsSC": 2\n'
    "  ICMarketsSC-Demo (Raw Trading Ltd)\n"
    "  ICMarketsSC-MT5 (Raw Trading Ltd)\n"
    "\n"
    'MT4 servers matching "ICMarketsSC": 1\n'
    "  ICMarketsSC-Live01 (company not known)\n"
    "\n"
    "Newest accounts: 3\n"
    "  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f mt5 510293 on Broker-Live (london): "
    "connected, can trade\n"
    "    Your user usr_9481a, your account acct_4421\n"
    "  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e70 mt4 2100458 on Broker-Demo (new-york): "
    "connected, can't trade (read_only)\n"
    "    Your user usr_9481a\n"
    "  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e71 mt5 733104 on Broker-Live (london): "
    "error (login_unknown), trading not known yet\n"
    "    Your user usr_2207c, your account acct_5100\n"
    "\n"
    "Webhooks: 2\n"
    '  wh_01j7k3m9qf2v8s5t6x4b0c1d2e "Production": active\n'
    "    Events: *\n"
    '  wh_01j7k3m9qf2v8s5t6x4b0c1d2f "Staging": auto_paused\n'
    "    Events: account.connected, account.status\n"
    "    Last failure: HTTP 500\n"
)
EXPECTED_CALLS = [
    ("GET", "/v1/capacity", {}),
    ("GET", "/v1/brokers/mt5/servers", {"q": "ICMarketsSC", "limit": "5"}),
    ("GET", "/v1/brokers/mt4/servers", {"q": "ICMarketsSC", "limit": "5"}),
    ("GET", "/v1/accounts", {"limit": "10"}),
    ("GET", "/v1/webhooks", {}),
]


@pytest.fixture(params=EXAMPLES)
def partners(request: pytest.FixtureRequest, run: Callable[..., Run]) -> Callable[..., Run]:
    example: str = request.param
    return lambda **env: run(example, **env)


def assert_only_read(mock: MockBrokersocket) -> None:
    """The five reads, in that order, each with its query, and nothing else."""
    assert [(call.method, call.path, call.query) for call in mock.calls] == [
        (method, PARTNERS_PATH + path, query) for method, path, query in EXPECTED_CALLS
    ]
    assert all(call.status == 200 for call in mock.calls)


def assert_no_placeholders(output: str) -> None:
    for token in ("None", "null", "NaN", "undefined"):
        assert token not in output


def test_prints_capacity_servers_accounts_and_webhooks_without_changing_anything(
    mock: MockBrokersocket, partners: Callable[..., Run]
) -> None:
    result = partners()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert result.stdout == DEFAULT_OUTPUT
    secrets = [PARTNER_KEY, KEY]
    for webhook in mock.broker.partner_webhooks:
        secrets += [webhook["url"], webhook["secret_hint"]]
    for secret in secrets:
        assert secret not in result.output


def test_prints_zero_counts_for_a_new_organization(
    mock: MockBrokersocket, partners: Callable[..., Run]
) -> None:
    mock.broker.partner_capacity = {
        "committed_slots": 0,
        "slots_used": 0,
        "slots_available": 0,
        "environments": [],
    }
    mock.broker.partner_servers = {"mt5": [], "mt4": []}
    mock.broker.partner_accounts = []
    mock.broker.partner_webhooks = []

    result = partners()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert result.stdout == (
        "Capacity: 0 of 0 slots used, 0 available\n"
        "\n"
        'MT5 servers matching "ICMarketsSC": 0\n'
        "\n"
        'MT4 servers matching "ICMarketsSC": 0\n'
        "\n"
        "Newest accounts: 0\n"
        "\n"
        "Webhooks: 0\n"
    )
    assert_no_placeholders(result.output)


def test_stops_at_one_page_and_says_there_are_more(
    mock: MockBrokersocket, partners: Callable[..., Run]
) -> None:
    accounts: list[PartnerAccount] = []
    for index in range(11):
        account = copy.deepcopy(mock.broker.partner_accounts[0])
        account["account_id"] = f"acc_{index:032x}"
        account["login"] = str(510000 + index)
        account["created_at"] = f"2026-12-27T21:{index:02d}:00.000Z"
        if index == 10:  # the newest, so it is shown
            account["read_only"] = False
            account["trade_allowed"] = False
            account["trade_disabled_reason"] = "broker_disabled"
        accounts.append(account)
    mock.broker.partner_accounts = accounts

    result = partners()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert "Newest accounts: 10" in result.stdout
    assert "  There are more: pass next_cursor as cursor to read the next page" in result.stdout
    assert "connected, can't trade (broker_disabled)" in result.stdout
    accounts_calls = [call for call in mock.calls if call.path == f"{PARTNERS_PATH}/v1/accounts"]
    assert len(accounts_calls) == 1
    assert isinstance(accounts_calls[0].answer["next_cursor"], str)


def test_refuses_another_partner_key(mock: MockBrokersocket, partners: Callable[..., Run]) -> None:
    other = "bsp_someoneelses0000000000000000000000000000000"

    result = partners(BROKERSOCKET_PARTNER_KEY=other)

    assert result.code != 0
    assert other not in result.output


def test_both_languages_print_the_same_text(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    python = run(EXAMPLES[0])
    node = run(EXAMPLES[1])

    assert python.code == node.code == 0
    assert python.stdout == node.stdout
    assert python.stderr == node.stderr == ""
