"""A partner organization's capacity, broker servers, accounts and webhooks, read with a
provisioning key. It only reads.

`read_capacity()`, `search_servers()`, `list_accounts()` and `list_webhooks()` return the API's
answers whole, as the SDK's types from `brokersocket.types`, to use in your own code. What this
script prints leaves out each webhook's URL and secret hint: a receiver's URL can carry a token of
its own, so keep it out of logs.
"""

from __future__ import annotations

import os

from brokersocket import BrokersocketPartners
from brokersocket.types import (
    PartnerAccount,
    PartnerAccountList,
    PartnerCapacity,
    PartnerPlatform,
    PartnerServerList,
    PartnerWebhookList,
)

# Part of a server's or company's name.
SERVER_SEARCH = "ICMarketsSC"


def read_capacity(client: BrokersocketPartners) -> PartnerCapacity:
    """How many account slots the organization has, uses and has left."""
    return client.capacity()


def search_servers(client: BrokersocketPartners, platform: PartnerPlatform) -> PartnerServerList:
    """The catalogued servers of one platform whose name or company holds SERVER_SEARCH."""
    return client.brokers.servers(platform, q=SERVER_SEARCH, limit=5)


def list_accounts(client: BrokersocketPartners) -> PartnerAccountList:
    """One page of the organization's accounts, newest first."""
    return client.accounts.list(limit=10)


def list_webhooks(client: BrokersocketPartners) -> PartnerWebhookList:
    """Every webhook endpoint of the organization."""
    return client.webhooks.list()


def trading_text(account: PartnerAccount) -> str:
    if account["trade_allowed"] is None:
        return "trading not known yet"
    if account["trade_allowed"]:
        return "can trade"
    return f"can't trade ({account['trade_disabled_reason']})"


def print_capacity(capacity: PartnerCapacity) -> None:
    print(
        f"Capacity: {capacity['slots_used']} of {capacity['committed_slots']} slots used, "
        f"{capacity['slots_available']} available"
    )
    for environment in capacity["environments"]:
        print(
            f"  {environment['region']}: {environment['status']}, "
            f"{environment['accounts']} accounts"
        )


def print_servers(platform: PartnerPlatform, servers: PartnerServerList) -> None:
    print(f'{platform.upper()} servers matching "{SERVER_SEARCH}": {len(servers["servers"])}')
    for server in servers["servers"]:
        company = server["company"] if server["company"] is not None else "company not known"
        print(f"  {server['server']} ({company})")


def print_accounts(page: PartnerAccountList) -> None:
    print(f"Newest accounts: {len(page['accounts'])}")
    for account in page["accounts"]:
        reason = "" if account["status_reason"] is None else f" ({account['status_reason']})"
        print(
            f"  {account['account_id']} {account['platform']} {account['login']} on "
            f"{account['server']} ({account['region']}): {account['status']}{reason}, "
            f"{trading_text(account)}"
        )
        yours = f"    Your user {account['external_user_id']}"
        if account["external_account_id"] is not None:
            yours += f", your account {account['external_account_id']}"
        print(yours)
    if page["next_cursor"] is not None:
        print("  There are more: pass next_cursor as cursor to read the next page")


def print_webhooks(webhooks: PartnerWebhookList) -> None:
    print(f"Webhooks: {len(webhooks['webhooks'])}")
    for webhook in webhooks["webhooks"]:
        # Not the URL or the secret hint: see the docstring at the top.
        print(f'  {webhook["id"]} "{webhook["name"]}": {webhook["status"]}')
        print(f"    Events: {', '.join(webhook['events'])}")
        if webhook["last_failure"] is not None:
            print(f"    Last failure: {webhook['last_failure']}")


def main() -> None:
    # Reads BROKERSOCKET_PARTNER_KEY. BROKERSOCKET_PARTNER_BASE_URL is for tests against a local
    # mock. Leave it unset.
    with BrokersocketPartners(base_url=os.environ.get("BROKERSOCKET_PARTNER_BASE_URL")) as client:
        capacity = read_capacity(client)
        mt5_servers = search_servers(client, "mt5")
        mt4_servers = search_servers(client, "mt4")
        accounts = list_accounts(client)
        webhooks = list_webhooks(client)
    print_capacity(capacity)
    print()
    print_servers("mt5", mt5_servers)
    print()
    print_servers("mt4", mt4_servers)
    print()
    print_accounts(accounts)
    print()
    print_webhooks(webhooks)


if __name__ == "__main__":
    main()
