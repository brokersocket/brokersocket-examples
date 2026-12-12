"""The workspace's Trade copiers and webhooks, read with the API key. It only reads.

`list_copiers()` and `list_webhooks()` return the API's answers whole (`{"copiers": [...]}` and
`{"webhooks": [...]}`), to use in your own code. What this script prints leaves out each webhook's
URL and secret hint: a receiver's URL can carry a token of its own, so keep it out of logs.
"""

from __future__ import annotations

import os

from brokersocket import Brokersocket
from brokersocket.types import CopierAccount, CopierList, WebhookList


def list_copiers(client: Brokersocket) -> CopierList:
    """Every copier of the key's workspace, the sandbox copier last."""
    return client.copiers.list()


def list_webhooks(client: Brokersocket) -> WebhookList:
    """Every webhook of the key's workspace, oldest first."""
    return client.webhooks.list()


def describe_account(account: CopierAccount) -> str:
    """An account as a copier sees it. `platform` is "mt5", "mt4" or "ctrader"."""
    where = f"{account['server']} ({account['location']})"
    return f"{account['platform']} {account['login']} on {where}"


def print_copiers(copiers: CopierList) -> None:
    print(f"Copiers: {len(copiers['copiers'])}")
    for copier in copiers["copiers"]:
        sandbox = " (sandbox)" if copier["is_sandbox"] else ""
        kill_switch = "engaged" if copier["kill_switch"] else "off"
        applied = "applied" if copier["applied"] else "not applied on every host yet"
        print(f'  {copier["id"]} "{copier["name"]}"{sandbox}: {copier["status"]}')
        print(f"    Kill switch {kill_switch}, revision {copier['revision']} {applied}")
        print(f"    Master    {describe_account(copier['master'])}")
        for follower in copier["followers"]:
            # Only the Follower's own setting: an enabled Follower copies nothing while the copier
            # is paused or blocked or its kill switch is engaged.
            setting = "enabled" if follower["enabled"] else "disabled"
            print(f"    Follower  {describe_account(follower['account'])}, {setting}")
        symbols = copier["symbols"]
        print(
            f"    Symbols: {symbols['confirmed']} confirmed, {symbols['to_check']} to check, "
            f"{symbols['unmapped']} unmapped"
        )
        last_24h = copier["last_24h"]
        if last_24h is not None:
            print(f"    Last 24 h: {last_24h['copied']} copied, {last_24h['skipped']} skipped")


def print_webhooks(webhooks: WebhookList) -> None:
    print(f"Webhooks: {len(webhooks['webhooks'])}")
    for webhook in webhooks["webhooks"]:
        # Not the URL or the secret hint: see the docstring at the top.
        accounts = webhook["accounts"]
        scope = "every account" if accounts is None else f"{len(accounts)} account(s)"
        print(f'  {webhook["id"]} "{webhook["name"]}": {webhook["status"]}, {scope}')
        print(f"    Events: {', '.join(webhook['events'])}")
        health, stats = webhook["health"], webhook["stats"]
        print(f"    Last 24 h: {stats['delivered_24h']} delivered, {stats['failed_24h']} failed")
        print(f"    Failed in a row: {health['consecutive_failures']}")


def main() -> None:
    # Reads the API key env. BROKERSOCKET_BASE_URL is only for tests against a local mock.
    with Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL")) as client:
        copiers = list_copiers(client)
        webhooks = list_webhooks(client)
    print_copiers(copiers)
    print()
    print_webhooks(webhooks)


if __name__ == "__main__":
    main()
