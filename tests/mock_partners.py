"""The mock's Partner API: capacity, broker servers, accounts and webhooks under /mock-partners.

The Partner API is its own host with its own key (bsp_...), and its /v1/webhooks and /v1/accounts
would clash with the workspace API's paths. So the mock serves it under PARTNERS_PATH on the same
address, as it does the Hosted EA services. It answers only the reads the partner examples make: a
cursor, a filter, a single read or any change is not modelled, so the caller reports it as
unsupported.

The Partner API isn't in the OpenAPI document (tests/openapi.json describes the workspace API), so
the default fixtures are annotated with the SDK's own types from brokersocket.types. Pyright then
checks their fields.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from brokersocket.types import (
    PartnerAccount,
    PartnerCapacity,
    PartnerServer,
    PartnerWebhook,
)

if TYPE_CHECKING:
    from mock_brokersocket import Broker

PARTNERS_PATH = "/mock-partners"
PARTNER_KEY = "bsp_mock0000000000000000000000000000000000000"


# The fixtures.


def partner_capacity() -> PartnerCapacity:
    """The docs' capacity example: 97 of 120 slots used across two active environments."""
    return {
        "committed_slots": 120,
        "slots_used": 97,
        "slots_available": 23,
        "environments": [
            {"region": "london", "status": "active", "accounts": 64},
            {"region": "new-york", "status": "active", "accounts": 33},
        ],
    }


def partner_servers() -> dict[str, list[PartnerServer]]:
    """The mt5 and mt4 catalogues: the docs' ICMarketsSC servers plus one per catalogue that
    doesn't match the search, so the filter is exercised."""
    return {
        "mt5": [
            {"server": "ICMarketsSC-Demo", "company": "Raw Trading Ltd"},
            {"server": "ICMarketsSC-MT5", "company": "Raw Trading Ltd"},
            {"server": "ExampleBroker-Demo", "company": "Example Broker Ltd"},
        ],
        "mt4": [
            {"server": "ICMarketsSC-Live01", "company": None},
            {"server": "ExampleBroker-Demo", "company": "Example Broker Ltd"},
        ],
    }


def partner_accounts() -> list[PartnerAccount]:
    """The organization's accounts, newest first: a connected trading account, a connected
    read-only one, and one whose login is unknown, so trading isn't known yet."""
    return [
        {
            "account_id": "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f",
            "platform": "mt5",
            "region": "london",
            "server": "Broker-Live",
            "login": "510293",
            "external_user_id": "usr_9481a",
            "external_account_id": "acct_4421",
            "label": "Primary Live",
            "status": "connected",
            "status_reason": None,
            "status_detail": None,
            "read_only": False,
            "trade_allowed": True,
            "trade_disabled_reason": None,
            "last_heartbeat_at": "2026-12-27T21:59:19.977Z",
            "created_at": "2026-12-27T21:50:02.114Z",
            "updated_at": "2026-12-27T21:50:09.870Z",
        },
        {
            "account_id": "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e70",
            "platform": "mt4",
            "region": "new-york",
            "server": "Broker-Demo",
            "login": "2100458",
            "external_user_id": "usr_9481a",
            "external_account_id": None,
            "label": None,
            "status": "connected",
            "status_reason": None,
            "status_detail": None,
            "read_only": True,
            "trade_allowed": False,
            "trade_disabled_reason": "read_only",
            "last_heartbeat_at": "2026-12-27T21:58:04.250Z",
            "created_at": "2026-12-27T21:40:02.114Z",
            "updated_at": "2026-12-27T21:40:10.005Z",
        },
        {
            "account_id": "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e71",
            "platform": "mt5",
            "region": "london",
            "server": "Broker-Live",
            "login": "733104",
            "external_user_id": "usr_2207c",
            "external_account_id": "acct_5100",
            "label": None,
            "status": "error",
            "status_reason": "login_unknown",
            "status_detail": "The login was interrupted before the broker confirmed it.",
            "read_only": None,
            "trade_allowed": None,
            "trade_disabled_reason": None,
            "last_heartbeat_at": None,
            "created_at": "2026-12-27T21:30:02.114Z",
            "updated_at": "2026-12-27T21:31:02.114Z",
        },
    ]


def partner_webhooks() -> list[PartnerWebhook]:
    """An active endpoint for every event and one auto-paused after a failure. Each URL carries a
    token of its own and each secret hint is in no id or name, so a test can tell neither reaches
    the output."""
    return [
        {
            "id": "wh_01j7k3m9qf2v8s5t6x4b0c1d2e",
            "name": "Production",
            "url": "https://receiver.example.com/hooks/brokersocket?token=tok_partner_secret",
            "events": ["*"],
            "status": "active",
            "secret_hint": "T7vQ",
            "previous_secret_expires_at": None,
            "last_failure": None,
            "created_at": "2026-12-27T21:40:12.004Z",
        },
        {
            "id": "wh_01j7k3m9qf2v8s5t6x4b0c1d2f",
            "name": "Staging",
            "url": "https://staging.example.com/hooks/brokersocket?token=tok_staging_secret",
            "events": ["account.connected", "account.status"],
            "status": "auto_paused",
            "secret_hint": "Z3pK",
            "previous_secret_expires_at": None,
            "last_failure": "HTTP 500",
            "created_at": "2026-12-26T18:12:00.000Z",
        },
    ]


# The calls.


def partner_answer(
    broker: Broker,
    method: str,
    path: str,
    query: dict[str, str],
    authorization: str | None,
) -> tuple[int, Any] | None:
    """The answer to a Partner API call, or None for one the mock doesn't model. `path` is after
    PARTNERS_PATH, such as /v1/capacity."""
    if not _authorised(authorization):
        return 401, {"error": "invalid_api_key", "message": "The API key is not valid."}
    if method != "GET":
        return None
    if path == "/v1/capacity":
        return 200, copy.deepcopy(broker.partner_capacity)
    for platform in ("mt5", "mt4"):
        if path == f"/v1/brokers/{platform}/servers" and set(query) <= {"q", "limit"}:
            return 200, {"servers": _servers(broker, platform, query)}
    if path == "/v1/accounts" and set(query) <= {"limit"}:
        return 200, _accounts(broker, query)
    if path == "/v1/webhooks":
        return 200, {"webhooks": copy.deepcopy(broker.partner_webhooks)}
    return None


def _authorised(authorization: str | None) -> bool:
    """Whether the call carries the partner key after `Bearer `. A missing key, the workspace API
    key or any other is invalid_api_key: the Partner API has no missing_api_key."""
    if authorization is None or not authorization.startswith("Bearer "):
        return False
    return authorization.removeprefix("Bearer ").strip() == PARTNER_KEY


def _servers(broker: Broker, platform: str, query: dict[str, str]) -> list[PartnerServer]:
    """The platform's servers whose name or company holds q, case-insensitively, up to limit
    (20 by default)."""
    term = query.get("q", "").lower()
    servers = [
        server
        for server in broker.partner_servers[platform]
        if term in server["server"].lower() or term in (server["company"] or "").lower()
    ]
    return copy.deepcopy(servers[: int(query.get("limit", 20))])


def _accounts(broker: Broker, query: dict[str, str]) -> dict[str, Any]:
    """One page of accounts, newest first, up to limit (50 by default), and a made-up cursor when
    the limit cuts them off."""
    limit = int(query.get("limit", 50))
    ordered = sorted(
        broker.partner_accounts, key=lambda account: account["created_at"], reverse=True
    )
    shown = ordered[:limit]
    return {
        "accounts": copy.deepcopy(shown),
        "next_cursor": "cur_more_accounts" if len(ordered) > limit else None,
    }
