"""python/control and node/control: the same read-only listing, checked on both."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest
from conftest import Run
from mock_brokersocket import KEY, MockBrokersocket

EXAMPLES = ["python/control/control.py", "node/control/control.ts"]
PLATFORMS = ["mt5", "mt4", "ctrader"]
# A receiver URL with a token of its own, and a secret hint no id or name could contain.
RECEIVER_URL = "https://receiver.example.com/hooks/brokersocket?token=tok_receiver_secret"
SECRET_HINT = "Q7xK"


@pytest.fixture(params=EXAMPLES)
def control(request: pytest.FixtureRequest, run: Callable[..., Run]) -> Callable[[], Run]:
    example: str = request.param
    return lambda: run(example)


def describe(account: dict[str, Any]) -> str:
    where = f"{account['server']} ({account['location']})"
    return f"{account['platform']} {account['login']} on {where}"


def assert_only_listed(mock: MockBrokersocket) -> None:
    """One read of each list and nothing else: the example never changes anything."""
    assert [(call.method, call.path) for call in mock.calls] == [
        ("GET", "/v1/copiers"),
        ("GET", "/v1/webhooks"),
    ]
    assert all(call.status == 200 for call in mock.calls)


def test_lists_every_copier_and_webhook_without_urls_or_secrets(
    mock: MockBrokersocket, control: Callable[[], Run]
) -> None:
    assert mock.broker.copiers and mock.broker.webhooks, "the mock answers non-empty lists"
    for webhook in mock.broker.webhooks:
        webhook["url"] = RECEIVER_URL
        webhook["secret_hint"] = SECRET_HINT

    result = control()

    assert result.code == 0, result.output
    assert_only_listed(mock)
    assert f"Copiers: {len(mock.broker.copiers)}" in result.stdout
    for copier in mock.broker.copiers:
        assert f'{copier["id"]} "{copier["name"]}"' in result.stdout
        assert f"Master    {describe(copier['master'])}" in result.stdout
        for follower in copier["followers"]:
            assert f"Follower  {describe(follower['account'])}" in result.stdout
    assert f"Webhooks: {len(mock.broker.webhooks)}" in result.stdout
    for webhook in mock.broker.webhooks:
        assert f'{webhook["id"]} "{webhook["name"]}": {webhook["status"]}' in result.stdout
        assert f"Events: {', '.join(webhook['events'])}" in result.stdout
    for secret in ("receiver.example.com", "tok_receiver_secret", SECRET_HINT, KEY):
        assert secret not in result.output


@pytest.mark.parametrize("master", PLATFORMS)
def test_shows_each_accounts_platform_in_any_mix(
    mock: MockBrokersocket, control: Callable[[], Run], master: str
) -> None:
    # A Master on one platform copying to a Follower on each of the other two.
    copier = mock.broker.copiers[0]
    follower = copier["followers"][0]
    copier["master"]["platform"] = master
    copier["followers"] = []
    for platform in PLATFORMS:
        if platform == master:
            continue
        other = copy.deepcopy(follower)
        other["id"] = f"cf_{platform}"
        other["account"]["platform"] = platform
        other["account"]["login"] = follower["account"]["login"] + len(copier["followers"]) + 1
        copier["followers"].append(other)

    result = control()

    assert result.code == 0, result.output
    assert_only_listed(mock)
    assert f"Master    {master} {copier['master']['login']} on" in result.stdout
    for other in copier["followers"]:
        assert f"Follower  {describe(other['account'])}" in result.stdout


def test_says_what_is_stopped_limited_or_not_yet_known(
    mock: MockBrokersocket, control: Callable[[], Run]
) -> None:
    copier = mock.broker.copiers[0]
    copier.update(status="paused", kill_switch=True, kill_switch_at=1794067801211, applied=False)
    copier["last_24h"] = None
    enabled, disabled = copier["followers"][0], copier["followers"][1]
    enabled["enabled"], disabled["enabled"] = True, False
    webhook = mock.broker.webhooks[0]
    webhook.update(status="auto_paused", paused_at=1794067801211, accounts=["acc_1", "acc_2"])
    webhook["health"]["consecutive_failures"] = 24

    result = control()

    assert result.code == 0, result.output
    assert_only_listed(mock)
    assert f'{copier["id"]} "{copier["name"]}": paused' in result.stdout
    assert f"Kill switch engaged, revision {copier['revision']} not applied" in result.stdout
    # An enabled Follower of a paused copier with its kill switch engaged is shown only as set
    # enabled, never as copying.
    assert f"Follower  {describe(enabled['account'])}, enabled" in result.stdout
    assert f"Follower  {describe(disabled['account'])}, disabled" in result.stdout
    assert "copying" not in result.stdout
    assert f'{webhook["id"]} "{webhook["name"]}": auto_paused, 2 account(s)' in result.stdout
    assert "Failed in a row: 24" in result.stdout


def test_says_so_when_there_is_nothing_to_list(
    mock: MockBrokersocket, control: Callable[[], Run]
) -> None:
    mock.broker.copiers = []
    mock.broker.webhooks = []

    result = control()

    assert result.code == 0, result.output
    assert_only_listed(mock)
    assert "Copiers: 0" in result.stdout
    assert "Webhooks: 0" in result.stdout
