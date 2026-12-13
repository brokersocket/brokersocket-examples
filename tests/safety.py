"""The rules every trading example keeps, checked on what it actually sent to the mock."""

from __future__ import annotations

import json
from typing import Any

from mock_brokersocket import ACCOUNT, MockBrokersocket

MARKET_FILLINGS = ("fok", "ioc")


def check_trades(mock: MockBrokersocket, magic: int, *, flattens: bool = False) -> None:
    """Fail if any trade the example sent breaks a rule.

    - It reached a demo hedging account, connected with trading allowed, the same login on the
      same server as when the example started (judged by the account as it was when the trade
      arrived).
    - Its idempotency key was in the journal before the call arrived, and a key is only ever
      sent again with exactly the same call (a retry), never for a different trade.
    - An order is the symbol's smallest volume, with a filling mode as `filling_ok` allows, and
      carries the example's magic number.
    - A close is for a position the example opened (or that carried its magic number before it
      started), for no more volume than that position had, with a filling mode as for an order,
      and carries the example's magic number.
    - Closing all positions happens only when the test says the example was asked to flatten the
      account (`flattens`), and then only as that: every pending order cancelled and every
      position closed (`cancel_pending`), with no filters.
    """
    started_on = (mock.start_account.get("login"), mock.start_account.get("server"))
    sent_with: dict[str, tuple[str, str, object]] = {}
    # Position ticket: (symbol, volume), for the positions the example may close.
    ours = {p["ticket"]: (p["symbol"], p["volume"]) for p in owned_at_start(mock, magic)}
    ours |= opened_by_orders(mock)
    prefix = f"/v1/accounts/{ACCOUNT}"
    for call in mock.trades():
        account = call.account or {}
        assert account["trade_mode"] == "demo", f"{call.path} reached an account that isn't demo"
        assert account["margin_mode"] == "hedging", f"{call.path} reached a netting account"
        assert (account["login"], account["server"]) == started_on, f"{call.path}: another login"
        assert account["status"] == "connected" and account["trade_allowed"], (
            f"{call.path}: not ready"
        )
        key = call.key
        assert key, f"{call.method} {call.path} was sent without an idempotency key"
        assert call.journal is not None and key in journal_keys(call.journal), (
            f"the key for {call.method} {call.path} wasn't saved before it was sent"
        )
        this = (call.method, call.path, call.body)
        assert sent_with.setdefault(key, this) == this, f"key {key} was used for two trades"

        if call.path == prefix + "/positions/close-all":
            assert flattens, "closed all positions without being asked to"
            assert call.body.get("cancel_pending") is True, "a close-all that leaves orders"
            assert not {"symbol", "side", "magic"} & set(call.body), "a close-all with filters"
        elif call.method == "POST" and call.path == prefix + "/orders":
            symbol = mock.broker.symbols[call.body["symbol"]]
            assert call.body["volume"] == symbol["volume_min"], "not the symbol's smallest volume"
            assert filling_ok(call.body, symbol, account), call.body.get("type_filling")
            assert call.body.get("magic") == magic, "an order without the example's magic number"
        elif "/positions/" in call.path:
            ticket = int(call.path.split("/positions/")[1].split("/")[0])
            assert ticket in ours, f"touched position {ticket}, which the example didn't open"
            symbol_name, volume = ours[ticket]
            assert call.body["volume"] <= volume + 1e-9, f"closed more of {ticket} than it opened"
            symbol = mock.broker.symbols[symbol_name]
            assert filling_ok(call.body, symbol, account), call.body.get("type_filling")
            assert call.body.get("magic") == magic, "a close without the example's magic number"
        else:
            raise AssertionError(f"an unexpected trade call: {call.method} {call.path}")


def filling_ok(body: dict[str, Any], symbol: dict[str, Any], account: dict[str, Any]) -> bool:
    """On MT5, none (the API then picks the symbol's mode) or a mode the symbol lists that a
    market order can use. On MT4, which has no filling modes (its symbols list none), no
    `type_filling` in the body at all. On cTrader, which fills market orders ioc only, ioc or
    none (ioc is its default)."""
    if account["platform"] == "mt4":
        return "type_filling" not in body
    filling = body.get("type_filling")
    if filling is None:
        return True
    return filling in MARKET_FILLINGS and filling in symbol["filling_modes"]


def owned_at_start(mock: MockBrokersocket, magic: int) -> list[dict[str, Any]]:
    """Positions carrying the magic that were on the account before the example traded."""
    return [p for p in mock.start_positions if p["magic"] == magic]


def opened_by_orders(mock: MockBrokersocket) -> dict[int, tuple[str, float]]:
    """Positions opened by orders the example placed, with what filled, from their requests as
    they stand now (a pending order's ticket is known only once it settles). A position's ticket
    on a hedging MT5 or MT4 account is its order's; a cTrader one has its own id, which the result
    carries in `position`."""
    prefix = f"/v1/accounts/{ACCOUNT}"
    ids = {
        call.answer["request"]
        for call in mock.trades()
        if call.path == prefix + "/orders"
        and isinstance(call.answer, dict)
        and "request" in call.answer
    }
    opened: dict[int, tuple[str, float]] = {}
    for request in (mock.broker.requests[i] for i in ids):
        result = request.get("result") or {}
        if result.get("deal"):
            ticket = result["position"] or result["order"]
            opened[ticket] = (request["sent"]["symbol"], result["volume"])
    return opened


def journal_keys(text: str) -> set[str]:
    return {json.loads(line)["key"] for line in text.splitlines() if line.strip()}
