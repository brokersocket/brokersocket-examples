"""A bot skeleton: a loop that reads a price, asks a signal what to hold, and trades to match.

Replace `decide()` with your own signal. What's around it is the part worth keeping:

- It trades only on a hedging account whose trade mode is demo, and reads the account again
  before every trade: if it stops being demo, or its login or server changes, the bot stops.
- It holds at most one position, of the symbol's smallest volume. Its orders carry its magic
  number, and while it trades it closes only positions that carry it: your other trades on the
  account are left alone unless you ask for an exit flag that closes everything (below). After
  each close it says what the close realised.
- Each trade's idempotency key is saved to a journal before the trade is sent. One run at a time
  holds the journal. On start, it settles what an earlier run left open, and refuses to trade
  while a trade may have executed without an answer.
- A pending trade is followed with requests.wait, which only looks it up. Any trade that doesn't
  end as a plain fill (no outcome yet, rejected, placed without a deal, settled by hand) stops
  the bot for you to look at, rather than have it trade on top.
- On exit it leaves its position as it is, and says which trades, if any, may still execute.
  With --flatten-on-exit it cancels every pending order and closes every position on the account
  (not only the bot's), and says whether the account is flat; it won't while an earlier run's
  trade has no known outcome. With --kill-switch-on-exit it engages the account's kill switch,
  which does the same and then refuses new trades until you lift it.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
from collections.abc import Callable
from typing import IO, Any, Literal, NoReturn

import brokersocket
from brokersocket import (
    AccountUnavailable,
    Brokersocket,
    BrokersocketError,
    OutcomeUnknown,
    TradeRequest,
)
from brokersocket.client import Account
from brokersocket.types import AccountView, CloseAllOutcome, PositionView, Realised

ACCOUNT = os.environ["BROKERSOCKET_ACCOUNT"]
SYMBOL = os.environ.get("BROKERSOCKET_SYMBOL", "EURUSD")  # exactly as your broker names it
MAGIC = 7310  # the bot's own number: MetaTrader keeps it on its orders, deals and positions
DEVIATION = 20  # points, for symbols with instant or request execution
LOOKBACK = 5  # prices the signal looks at
JOURNAL = pathlib.Path("bot-journal.jsonl")
LOCK = pathlib.Path("bot-journal.lock")
FLATTEN = "flatten the account"  # the journal's intent for a close-all with cancel_pending

Want = Literal["long", "flat"]
# The filling modes a market order can use.
MARKET_FILLINGS: tuple[Literal["fok", "ioc"], ...] = ("fok", "ioc")


def market_filling(allowed: list[str]) -> Literal["fok", "ioc"] | None:
    """A filling mode a symbol allows that a market order can use, if there is one."""
    return next((mode for mode in MARKET_FILLINGS if mode in allowed), None)


def realised_text(request_id: str, realised: Realised | None) -> str:
    """What a close realised: the totals of its closing deals, once the broker has reported them
    all. Until then there are no amounts (never 0 in their place): look the request up later."""
    if realised is None:
        return "realised: nothing on record (its deals are in the account's history)"
    if "profit" in realised:  # status "known": every closing deal is known
        return (
            f"realised profit {realised['profit']}, commission {realised['commission']}, "
            f"swap {realised['swap']}, fee {realised['fee']} {realised['currency']}"
        )
    # "pending": the broker hasn't reported all of its deals yet. "unknown": they can't be told
    # apart until the trade server's answer names its order.
    return f"realised: {realised['status']} (look up {request_id} later for the totals)"


def decide(prices: list[float]) -> Want | None:
    """The signal: what to hold now, or None to keep what's held. Replace it with your own.

    This one is a toy breakout: long when the price goes above the last few, flat when it goes
    below them.
    """
    if len(prices) <= LOOKBACK:
        return None
    *before, latest = prices[-LOOKBACK - 1 :]
    if latest > max(before):
        return "long"
    if latest < min(before):
        return "flat"
    return None


class Stop(Exception):
    """Something the bot can't trade past: it stops."""


# The journal: each trade's key is written before the trade is sent, and its outcome once known.


def lock_journal() -> IO[str]:
    """Hold the journal for this run, so two runs never trade from one journal at once. The
    operating system lets go of the lock when the process ends, however it ends."""
    file = LOCK.open("a")
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        raise Stop(f"Another run of the bot is using {JOURNAL} in this folder.") from None
    return file


def note(entry: dict[str, Any]) -> None:
    with JOURNAL.open("a") as file:
        file.write(json.dumps(entry) + "\n")
        file.flush()
        os.fsync(file.fileno())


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
        if "request" not in entry and entry["intent"] == FLATTEN:
            # A close-all reaches past the bot's magic number, and only its own key can finish it
            # without a second close or cancellation of anything it sent.
            raise Stop(
                f"An earlier flatten (key {entry['key']}) may have executed: its answer never "
                "came back, and it may have closed or cancelled anything on the account. Check "
                f"every position, pending order and deal in the account's history, not only magic "
                f"{MAGIC}. To finish it, send close_all again with the same key and the same body "
                f"(cancel_pending true, deviation {DEVIATION}): that sends only what never reached "
                f"the broker. Then remove its lines from {JOURNAL}."
            )
        if "request" not in entry:
            raise Stop(
                f"An earlier trade ({entry['intent']}, key {entry['key']}) may have executed: its "
                f"answer never came back. Check the account's positions and history for magic "
                f"{MAGIC}, then remove its lines from {JOURNAL}."
            )
        request = acct.requests.wait(entry["request"])  # lookups only: sends nothing
        note({"key": entry["key"], "state": request.state, "final": request.final})
        if not request.final:
            raise Stop(f"An earlier trade ({request.id}) is still {request.state}.")
        print(f"An earlier trade settled: {request.id} {request.state}")
        if not filled(request) or request.state == "partial":
            # Stricter than a trade sent now: anything but a full fill is for you to look at
            # (a partial close leaves part of a position). It is settled in the journal, so the
            # next run goes on once you have.
            raise Stop(
                f"An earlier trade ended {request.state}, not a full fill: look at the account."
            )


def send(acct: Account, intent: str, call: Callable[[str], TradeRequest]) -> TradeRequest:
    """Send one trade with a key saved first, and follow it until it has an outcome."""
    key = brokersocket.new_key()
    note({"key": key, "intent": intent})  # saved before anything is sent
    try:
        request = call(key)
    except OutcomeUnknown as error:
        raise Stop(f"No answer for '{intent}' after the client's retries.") from error
    except BrokersocketError as error:
        note({"key": key, "final": True, "refused": str(error)})  # refused: nothing was sent
        raise Stop(f"'{intent}' was refused: {error}") from error
    note({"key": key, "request": request.id, "state": request.state, "final": request.final})
    print(f"{intent}: {request.id} {request.state}")
    if request.outstanding:
        request = acct.requests.wait(request.id)  # lookups only: never sends it again
        note({"key": key, "state": request.state, "final": request.final})
        print(f"{intent}: {request.id} {request.state}")
    return request


def filled(request: TradeRequest) -> bool:
    """The broker took it and made a deal. `completed` alone isn't a fill."""
    return request.accepted and bool(request.result["deal"])


class Bot:
    def __init__(self, acct: Account) -> None:
        self.acct = acct
        self.identity: tuple[int, str] | None = None
        account = self.check_account()
        self.identity = (account["login"], account["server"])
        symbol = acct.symbols.get(SYMBOL)
        # A cTrader symbol lists only ioc, and its trades use that. Elsewhere they leave
        # type_filling out: MT4 has no filling modes, and on MT5 the API picks the one the symbol
        # allows (and refuses the trade, 422 filling_unavailable, where it allows none).
        self.filling: Literal["fok", "ioc"] | None = None
        if account["platform"] == "ctrader":
            self.filling = market_filling(symbol["filling_modes"])
            if self.filling is None:
                raise Stop(f"{SYMBOL} allows neither fok nor ioc: no market orders.")
        if symbol.get("trading") != "full":
            raise Stop(f"{SYMBOL} can't be bought and sold now (trading: {symbol.get('trading')}).")
        self.volume = symbol["volume_min"]
        self.needs_price = symbol.get("execution") in ("instant", "request")
        self.prices: list[float] = []

    def check_orders(self) -> None:
        """The bot never leaves an order waiting: one with its magic number needs a look."""
        if any(order["magic"] == MAGIC for order in self.acct.orders.list()):
            raise Stop(f"A pending order with magic {MAGIC} is on the account: look at it first.")

    def check_account(self, *, ready: bool = True) -> AccountView:
        """The account, read fresh: still demo, hedging, and the same login on the same server.
        With `ready`, also connected with trading allowed, as it must be for a buy or a close
        (the kill switch engages without it: it sweeps once the terminal is back)."""
        account = self.acct.get()
        if account.get("trade_mode") != "demo":
            raise Stop(f"The account's trade mode is {account.get('trade_mode')!r}, not demo.")
        if account.get("margin_mode") != "hedging":
            # On a netting account, a position holds everyone's volume on its symbol.
            raise Stop("The bot trades only hedging accounts.")
        if self.identity not in (None, (account["login"], account["server"])):
            raise Stop("The account's login or server changed: its positions aren't the bot's.")
        if ready and (account["status"] != "connected" or not account.get("trade_allowed")):
            raise Stop(f"The account isn't ready to trade (status {account['status']}).")
        return account

    def mine(self) -> list[PositionView]:
        """The bot's positions: the symbol's, carrying its magic number. Read fresh each time."""
        return [
            p for p in self.acct.positions.list() if p["symbol"] == SYMBOL and p["magic"] == MAGIC
        ]

    def step(self) -> None:
        try:
            tick = self.acct.symbols.tick(SYMBOL)
        except BrokersocketError as error:  # after the client's own retries: try the next step
            print(f"no price this time: {error}")
            return
        self.prices = [*self.prices[-LOOKBACK:], (tick["bid"] + tick["ask"]) / 2]
        want = decide(self.prices)
        if want is None:
            return
        held = self.mine()
        if want == "long" and not held:
            self.check_account()
            self.buy(tick["ask"])
        elif want == "flat" and held:
            for position in held:
                self.check_account()  # before each close: the account can change during one
                self.close(position, tick["bid"])

    def buy(self, ask: float) -> None:
        order = send(
            self.acct,
            f"buy {self.volume} {SYMBOL}",
            lambda key: self.acct.orders.place(
                symbol=SYMBOL,
                type="buy",
                volume=self.volume,
                type_filling=self.filling,
                price=ask if self.needs_price else None,
                deviation=DEVIATION if self.needs_price else None,
                magic=MAGIC,
                idempotency_key=key,
            ),
        )
        if not filled(order):
            raise Stop(f"The buy didn't end as a fill: {order.state} {order.message}")

    def close(self, position: PositionView, bid: float) -> None:
        closed = send(
            self.acct,
            f"close position {position['ticket']}",
            lambda key: self.acct.positions.close(
                position["ticket"],
                volume=position["volume"],
                type_filling=self.filling,
                price=bid if self.needs_price else None,
                deviation=DEVIATION if self.needs_price else None,
                magic=MAGIC,
                idempotency_key=key,
            ),
        )
        if not filled(closed) or closed.state == "partial":
            raise Stop(f"The close didn't end as a full fill: {closed.state} {closed.message}")
        print(f"close position {position['ticket']}: {realised_text(closed.id, closed.realised)}")


def engage_kill_switch(bot: Bot | None, acct: Account) -> None:
    if bot is None:
        print("Not engaging the kill switch: the bot never started trading.")
        return
    try:
        bot.check_account(ready=False)
    except Stop as error:
        print(f"Not engaging the kill switch: {error}")
        return
    print("Engaging the kill switch: every position and pending order on the account is closed.")
    try:
        outcome = acct.kill_switch.engage(deviation=DEVIATION)
    except AccountUnavailable as error:
        # Engaged all the same: the sweep runs when the terminal is back.
        print(f"Engaged, but the terminal didn't answer: {error.kill_switch}")
        return
    print(f"Kill switch engaged. Flat: {outcome['flat']}. Lift it in the dashboard or the API.")
    for swept in outcome["closed"]:
        request = swept["request"]
        realised = realised_text(request["request"], request.get("realised"))
        print(f"  position {swept['position']}: close {request['state']}, {realised}")
    for request_id in outcome["unanswered"]:
        print(f"  {request_id} has no outcome yet: if it fills, the kill switch closes it")


def flatten_account(bot: Bot | None, acct: Account) -> bool:
    """Cancel every pending order and close every position on the account, the bot's and anyone
    else's, in one close-all with cancel_pending. Unlike the kill switch, it doesn't block new
    trades. True only if the account ends flat."""
    if bot is None:
        print("Not flattening the account: the bot never started trading.")
        return False
    if not ready_to_flatten(bot, "Not flattening the account"):
        return False
    print("Flattening the account: every pending order is cancelled and every position closed.")
    key = brokersocket.new_key()
    note({"key": key, "intent": FLATTEN})  # saved before anything is sent
    outcome = close_everything(acct, key)
    if outcome is None:
        return False
    unsent = outcome["failed"] + outcome.get("cancel_failed", [])
    if unsent and not outcome["flat"]:
        # Nothing reached the broker for these. The same key sends only them: never a second
        # close or cancellation for what it sent, and never a touch on anything opened since.
        print(f"{len(unsent)} never reached the broker: sending the same key again for them.")
        time.sleep(max((refused.get("retry_after") or 0) for refused in unsent))
        if not ready_to_flatten(bot, "Not sending the same key again"):
            # The first call answered: what it sent is in its answer, and the rest never left.
            note({"key": key, "final": True, "flat": False})
            return False
        outcome = close_everything(acct, key)
        if outcome is None:
            return False
    note({"key": key, "final": True, "flat": outcome["flat"]})
    if not outcome["flat"]:
        # A rejected close, or a trade without a known outcome that may still open something:
        # the same key won't touch either. A new key reads the account again.
        print(
            f"{outcome['message']} To close what is open now, flatten again: a new key reads the "
            "account afresh."
        )
    return outcome["flat"]


def ready_to_flatten(bot: Bot, refusal: str) -> bool:
    """A close-all sends trades, so like a buy it needs the same demo account, connected with
    trading allowed. Read fresh before each call, the same key's second one included."""
    try:
        bot.check_account()
    except (Stop, BrokersocketError) as error:
        print(f"{refusal}: {error}")
        return False
    return True


def close_everything(acct: Account, key: str) -> CloseAllOutcome | None:
    """One close-all with cancel_pending under `key`, reported. None if it got no outcome."""
    try:
        outcome = acct.positions.close_all(
            cancel_pending=True, deviation=DEVIATION, idempotency_key=key
        )
    except OutcomeUnknown:
        print(
            f"No answer to the close-all: it may have closed or cancelled some. Its key {key} "
            "stays open, and the next run says how to check the account and finish it."
        )
        return None
    except BrokersocketError as error:
        note({"key": key, "final": True, "refused": str(error)})  # refused: nothing was sent
        print(f"The close-all was refused: {error}")
        return None
    # Sent: each in `cancellations` and `closed`, whatever its state (a rejected one included).
    for swept in outcome.get("cancellations", []):
        print(f"  order {swept['order']}: cancel {swept['request']['state']}")
    for swept in outcome["closed"]:
        request = swept["request"]
        realised = realised_text(request["request"], request.get("realised"))
        print(f"  position {swept['position']}: close {request['state']}, {realised}")
    # Not sent: nothing reached the broker for these.
    for refused in outcome.get("cancel_failed", []):
        print(f"  order {refused['order']}: nothing sent ({refused['error']})")
    for refused in outcome["failed"]:
        print(f"  position {refused['position']}: nothing sent ({refused['error']})")
    print(
        f"Flat: {outcome['flat']}. Positions left: {outcome.get('remaining')}, "
        f"pending orders left: {outcome.get('orders_remaining')}."
    )
    return outcome


def report_open_trades() -> bool:
    """Say which trades may still execute. True if there are any."""
    entries = open_entries()
    for entry in entries:
        where = f"request {entry['request']}" if "request" in entry else "no answer came back"
        print(f"May still execute: {entry['intent']} (key {entry['key']}, {where})")
    return bool(entries)


def stop(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="A bot skeleton that trades a demo account.")
    parser.add_argument("--interval", type=float, default=5, help="seconds between steps")
    parser.add_argument("--steps", type=int, default=0, help="stop after this many (0: never)")
    on_exit = parser.add_mutually_exclusive_group()
    on_exit.add_argument(
        "--flatten-on-exit",
        action="store_true",
        help="on exit, cancel EVERY pending order and close EVERY position on the account, not "
        "only the bot's (new trades are not blocked)",
    )
    on_exit.add_argument(
        "--kill-switch-on-exit",
        action="store_true",
        help="on exit, engage the account's kill switch: closes EVERY position and pending order "
        "on the account, not only the bot's, and blocks new trades until it is lifted",
    )
    options = parser.parse_args()

    # BROKERSOCKET_BASE_URL is for tests against a local mock; leave it unset.
    acct = Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL")).account(ACCOUNT)
    try:
        lock = lock_journal()
    except Stop as error:
        stop(str(error))

    bot: Bot | None = None
    settled = False  # what an earlier run left open
    failure: str | None = None
    try:
        bot = Bot(acct)  # checks the account before anything else
        settle_journal(acct)
        settled = True
        bot.check_orders()
        print(f"Trading {bot.volume} {SYMBOL} with magic {MAGIC}. Ctrl+C stops.")
        step = 0
        while options.steps == 0 or step < options.steps:
            bot.step()
            step += 1
            time.sleep(options.interval)
    except Stop as error:
        failure = str(error)
    except KeyboardInterrupt:
        pass  # the usual way to stop it
    finally:
        try:
            if options.flatten_on_exit and not settled and open_entries():
                # A flatten under a new key would trade on top of the earlier run's trade, which
                # may still execute: the journal is there to stop that.
                print("Not flattening the account: an earlier run's trade has no known outcome.")
                failure = failure or "The account isn't flat."
            elif options.flatten_on_exit:
                if not flatten_account(bot, acct):
                    failure = failure or "The account isn't flat."
            elif options.kill_switch_on_exit:
                engage_kill_switch(bot, acct)
            elif bot is not None:
                print(f"Stopped. Left as they are: {len(bot.mine())} of the bot's positions.")
        except BrokersocketError as error:
            print(
                f"Stopped. The bot's positions are unknown: the account couldn't be read ({error})"
            )
            failure = failure or "The account couldn't be read on exit."
        finally:
            # The journal is local: this runs whatever the account answered.
            if report_open_trades():
                failure = failure or "Some trades have no known outcome yet."
            lock.close()
    if failure is not None:
        stop(failure)


if __name__ == "__main__":
    main()
