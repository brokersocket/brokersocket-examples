"""Read a demo account, buy the smallest volume a symbol allows, handle the outcome, close it.

It trades only on a hedging account whose trade mode is demo, and only ever closes the position its
own order opened (found by this script's magic number). It won't buy while an earlier run's
position or order is still on the account.
"""

from __future__ import annotations

import atexit
import json
import os
import pathlib
import signal
import sys
from collections.abc import Callable
from typing import Any, Literal, NoReturn

import brokersocket
from brokersocket import Brokersocket, BrokersocketError, OutcomeUnknown, TradeRequest
from brokersocket.client import Account
from brokersocket.types import AccountView, Realised

ACCOUNT = os.environ["BROKERSOCKET_ACCOUNT"]
SYMBOL = os.environ.get("BROKERSOCKET_SYMBOL", "EURUSD")  # exactly as your broker names it
MAGIC = 4021  # this script's own number: MetaTrader keeps it on the order, its deals and position
DEVIATION = 20  # points, for symbols with instant or request execution
JOURNAL = pathlib.Path("quickstart-journal.jsonl")
LOCK = pathlib.Path("quickstart-journal.lock")
# The filling modes a market order can use.
MARKET_FILLINGS: tuple[Literal["fok", "ioc"], ...] = ("fok", "ioc")


def market_filling(allowed: list[str]) -> Literal["fok", "ioc"] | None:
    """A filling mode a symbol allows that a market order can use, if there is one."""
    return next((mode for mode in MARKET_FILLINGS if mode in allowed), None)


def realised_text(request_id: str, realised: Realised | None) -> str:
    """What a close realised: the totals of its closing deals, once the broker has reported them
    all. Until then there are no amounts (never 0 in their place): look the request up later."""
    if realised is None:
        return "Realised: nothing on record. Its deals are in the account's history."
    if "profit" in realised:  # status "known": every closing deal is known
        return (
            f"Realised: profit {realised['profit']}, commission {realised['commission']}, "
            f"swap {realised['swap']}, fee {realised['fee']} {realised['currency']}"
        )
    if realised["status"] == "pending":
        return (
            f"Realised: pending, the broker hasn't reported all of its deals yet. "
            f"Look up {request_id} later for the totals."
        )
    # "unknown": its deals can't be told apart until the trade server's answer names its order.
    return (
        f"Realised: {realised['status']}, its deals can't be told apart yet. "
        f"Look up {request_id} later, or read the account's history."
    )


def stop(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


# The journal: each trade's idempotency key is written here before the trade is sent, and its
# outcome once it is known. If the script dies in between, the next run finds the open entry.


def note(entry: dict[str, Any]) -> None:
    with JOURNAL.open("a") as file:
        file.write(json.dumps(entry) + "\n")
        file.flush()
        os.fsync(file.fileno())


def lock_journal() -> None:
    """Hold the journal for this run, so two runs never start from the same journal at once.

    The lock file is created only if it doesn't exist, holds this process's id, and is removed
    when the script exits (Ctrl+C and kill included). The TypeScript quickstart uses the same
    file the same way, so the two never share a journal at once either. Only a run killed
    outright (kill -9) leaves it behind.
    """
    try:
        lock = os.open(LOCK, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    except FileExistsError:
        stop(
            f"Another run of the quickstart is using {JOURNAL} in this folder. "
            f"If none is running any more, delete {LOCK}."
        )
    with os.fdopen(lock, "w") as file:
        file.write(str(os.getpid()))
    atexit.register(LOCK.unlink, missing_ok=True)
    signal.signal(signal.SIGTERM, exit_on_kill)


def exit_on_kill(signum: int, frame: object) -> None:
    """A plain kill (SIGTERM) exits as Ctrl+C does, so the lock is removed."""
    sys.exit(143)


def open_entries() -> list[dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    if JOURNAL.exists():
        for line in JOURNAL.read_text().splitlines():
            entry = json.loads(line)
            entries.setdefault(entry["key"], {}).update(entry)
    return [entry for entry in entries.values() if not entry.get("final")]


def settle_journal(acct: Account) -> None:
    """Finish what an earlier run left open before trading again."""
    for entry in open_entries():
        if "request" not in entry:
            # Sent, but no answer came back: it may have executed, and only the same key can
            # find out. Don't trade on top of it.
            stop(
                f"An earlier trade ({entry['intent']}, key {entry['key']}) may have executed: "
                f"its answer never came back. Check the account's positions and history for "
                f"magic {MAGIC}, then remove its lines from {JOURNAL}."
            )
        request = acct.requests.wait(entry["request"])  # lookups only: sends nothing
        note({"key": entry["key"], "state": request.state, "final": request.final})
        if not request.final:
            stop(f"An earlier trade ({request.id}) is still {request.state}: try again later.")
        print(f"An earlier trade settled: {request.id} {request.state}")


def send(acct: Account, intent: str, call: Callable[[str], TradeRequest]) -> TradeRequest:
    """Send one trade with a key saved first, and follow it until it has an outcome."""
    key = brokersocket.new_key()
    note({"key": key, "intent": intent})  # saved before anything is sent
    try:
        request = call(key)
    except OutcomeUnknown:
        stop(
            f"No answer for '{intent}' after the client's retries: it may have executed. "
            f"Its key {key} stays open in {JOURNAL}; check the account before running again."
        )
    except BrokersocketError as error:
        # Refused, so nothing was sent: 422 filling_unavailable, say, when the symbol leaves no
        # filling mode to pick.
        note({"key": key, "final": True, "refused": str(error)})
        stop(f"'{intent}' was refused: {error}")
    note({"key": key, "request": request.id, "state": request.state, "final": request.final})
    if request.outstanding:
        print(f"{request.id} is {request.state}: no answer from the trade server yet, waiting")
        request = acct.requests.wait(request.id)  # lookups only: never sends it again
        note({"key": key, "state": request.state, "final": request.final})
    if not request.final:
        stop(f"{request.id} is still {request.state}: it may still execute. Run again later.")
    return request


def check_account(account: AccountView, started_on: tuple[int, str]) -> None:
    """Stop unless the account can be traded here. Run on a fresh read before every trade: an
    account can change while the script waits (its owner logs it in elsewhere, say)."""
    if account.get("trade_mode") != "demo":
        stop(
            f"This account's trade mode is {account.get('trade_mode')!r}. "
            "The quickstart trades only on demo accounts."
        )
    if account.get("margin_mode") != "hedging":
        # On a netting account a position holds every trade's volume on its symbol, so closing
        # "this script's" position would close other trades too.
        stop("The quickstart trades only hedging accounts.")
    if (account["login"], account["server"]) != started_on:
        stop("The account's login or server changed since the script started: not trading on it.")
    if account["status"] != "connected" or not account.get("trade_allowed"):
        stop("The account isn't ready to trade: it must be connected with trading allowed.")


def main() -> None:
    # BROKERSOCKET_BASE_URL is for tests against a local mock; leave it unset.
    client = Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL"))  # reads the API key env
    acct = client.account(ACCOUNT)

    account = acct.get()
    print(
        f"Account {account['login']} on {account['server']}: {account['status']}, "
        f"balance {account.get('balance')} {account.get('currency')}"
    )
    started_on = (account["login"], account["server"])
    check_account(account, started_on)

    lock_journal()
    round_trip(acct, started_on, account["platform"])


def round_trip(acct: Account, started_on: tuple[int, str], platform: str) -> None:
    """Buy the smallest volume, follow it to an outcome, and close what it opened."""
    settle_journal(acct)
    # A position or order from an earlier run (one that crashed, or settled late) comes first.
    leftovers = [p["ticket"] for p in acct.positions.list() if p["magic"] == MAGIC]
    leftovers += [o["ticket"] for o in acct.orders.list() if o["magic"] == MAGIC]
    if leftovers:
        stop(
            f"An earlier run left {leftovers} with magic {MAGIC} on the account. "
            "Close it in the dashboard, then run again."
        )

    # The volume comes from the symbol: the trade server rejects one outside its minimum and step.
    # On MT5 the trades leave the filling mode out, and the API picks the one the symbol allows
    # (fok, else ioc, else what its execution takes); `sent["type_filling"]` says which it sent.
    # Where the symbol leaves none to pick, the API refuses the trade (422 filling_unavailable)
    # and sends nothing. MT4 has no filling modes, so its trades leave it out too. A cTrader
    # symbol lists only ioc, and its trades use that.
    symbol = acct.symbols.get(SYMBOL)
    filling = None
    if platform == "ctrader":  # "mt5", "mt4" or "ctrader"
        filling = market_filling(symbol["filling_modes"])
        if filling is None:
            stop(
                f"{SYMBOL} allows neither fok nor ioc ({symbol['filling_modes']}): no market order."
            )
    if symbol.get("trading") != "full":
        stop(f"{SYMBOL} can't be bought and sold now (trading: {symbol.get('trading')}).")
    volume = symbol["volume_min"]
    needs_price = symbol.get("execution") in ("instant", "request")

    check_account(acct.get(), started_on)
    price = acct.symbols.tick(SYMBOL)["ask"] if needs_price else None
    order = send(
        acct,
        f"buy {volume} {SYMBOL}",
        lambda key: acct.orders.place(
            symbol=SYMBOL,
            type="buy",
            volume=volume,
            type_filling=filling,  # None (on MT5 and MT4) is left out of the order
            price=price,
            deviation=DEVIATION if needs_price else None,
            magic=MAGIC,
            idempotency_key=key,
        ),
    )

    if order.state in ("rejected", "not_sent", "not_executed"):
        print(f"Not filled: {order.state} {order.retcode_name or ''} {order.message}")
        return
    if order.state == "executed":
        print(f"Settled as executed by the account's owner: look for magic {MAGIC} in positions.")
        return
    # completed, placed or partial: the broker took it. A fill has a deal; completed alone isn't.
    if not order.result["deal"]:
        print(f"{order.state}, but not filled: order {order.result['order']}, no deal")
        return
    print(
        f"Filled: deal {order.result['deal']}, {order.result['volume']} at {order.result['price']}"
        + filled_with(order, platform)
    )

    # The position this order opened, whose identifier is the result's `position`. On MT5 and MT4
    # it is also the order's ticket. A cTrader position has an id of its own, so there the order's
    # ticket never stands in for it.
    opened = order.result["position"]
    if not opened:
        if platform == "ctrader":
            stop(
                f"Filled, but the result names no position (order {order.result['order']}). "
                f"Check the account's open positions for magic {MAGIC} and close it there."
            )
        opened = order.result["order"]
    mine = [
        position
        for position in acct.positions.list()
        if position["identifier"] == opened and position["magic"] == MAGIC
    ]
    if not mine:
        print("Its position is already closed.")
    for position in mine:
        check_account(acct.get(), started_on)
        price = acct.symbols.tick(SYMBOL)["bid"] if needs_price else None
        closed = send(
            acct,
            f"close {position['volume']} of position {position['ticket']}",
            lambda key, position=position, price=price: acct.positions.close(
                position["ticket"],
                volume=position["volume"],  # all of it: a partial fill opened less
                type_filling=filling,
                price=price,
                deviation=DEVIATION if needs_price else None,
                magic=MAGIC,
                idempotency_key=key,
            ),
        )
        if not (closed.accepted and closed.result["deal"]):
            stop(f"Position {position['ticket']} not closed: {closed.state} {closed.message}")
        # A deal can close part of it: read the account again rather than assume. Match on the
        # identifier, as MT4 gives what is left a new ticket.
        left = [p for p in acct.positions.list() if p["identifier"] == position["identifier"]]
        if left:
            stop(f"Position {position['ticket']} is only partly closed: {left[0]['volume']} left.")
        print(
            f"Closed position {position['ticket']}: deal {closed.result['deal']}"
            + filled_with(closed, platform)
        )
        print(realised_text(closed.id, closed.realised))


def filled_with(request: TradeRequest, platform: str) -> str:
    """On MT5, the filling mode the API picked from the symbol for a trade that left it out."""
    return f" (filling {request.sent['type_filling']})" if platform == "mt5" else ""


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        for entry in open_entries():
            print(f"May still execute: {entry['intent']} (key {entry['key']})", file=sys.stderr)
        sys.exit(130)
