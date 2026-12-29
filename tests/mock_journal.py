"""The mock's Journal: the trades, playbooks, tags and day notes the /v1/journal calls answer from.

The totals and statistics are worked out from the trades, as the API works them out, so they agree
with whatever trades a test sets. `mock_brokersocket` routes the calls here, and checks each body
and answer against the OpenAPI document."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

if TYPE_CHECKING:
    from mock_brokersocket import Broker

Json = dict[str, Any]
Answer = tuple[int, Any]

# The Journal's own id for the mock account's login.
JOURNAL_ACCOUNT = "ja_01kc3m9qf2v8s5t6x4b0c1d2e7"
# The default trades, newest first.
OPEN_TRADE = "jt_01kc3m9qp3a2b3c4d5e6f7a8b9"
WON_TRADE = "jt_01kc3m9qp1a2b3c4d5e6f7a8b9"  # reviewed, with the playbook and a tag
LOST_TRADE = "jt_01kc3m9qp2a2b3c4d5e6f7a8b9"  # not reviewed, with a mistake tag
HOSTED_EA_TRADE = "jt_01kc3m9qp4a2b3c4d5e6f7a8b9"  # won by a hosted EA, not reviewed
PLAYBOOK = "pb_01kc3m9qk1a2b3c4d5e6f7a8b9"
CHECKS = ("pc_01kc3m9qm1a2b3c4d5e6f7a8b9", "pc_01kc3m9qm2a2b3c4d5e6f7a8b9")
MISTAKE_TAG = "tg_01kc3m9qh1a2b3c4d5e6f7a8b9"
CONDITION_TAG = "tg_01kc3m9qh2a2b3c4d5e6f7a8b9"
CUSTOM_TAG = "tg_01kc3m9qh3a2b3c4d5e6f7a8b9"
ROUTINE = ("dr_01kc3m9qn1a2b3c4d5e6f7a8b9", "dr_01kc3m9qn2a2b3c4d5e6f7a8b9")
JOURNAL_DAY = "2026-12-17"  # the day WON_TRADE closed, with a premarket note and a rule event
# The mock's "now": what `to` is without a filter, and when a change to notes is saved.
TODAY = "2026-12-18"
SAVED_AT = "2026-12-18T09:00:00.000Z"

MAX_NOTE = 10_000
# What a trade has only when it is read on its own, and lists leave out.
DETAIL_FIELDS = {
    "position",
    "auto_risk",
    "initial_sl",
    "initial_tp",
    "planned_rr",
    "breakeven_price",
    "mae",
    "mfe",
    "estimated_from",
    "capture_efficiency",
    "fills",
    "events",
    "checklist",
    "notes",
    "copies",
}


# The fixtures.


def journal_tags() -> list[Json]:
    return [
        {"id": MISTAKE_TAG, "kind": "mistake", "name": "Moved SL"},
        {"id": CUSTOM_TAG, "kind": "custom", "name": "News day"},
        {"id": CONDITION_TAG, "kind": "condition", "name": "Trending"},
    ]


def journal_playbooks() -> list[Json]:
    """The workspace's playbooks, without the figures the mock works out from the trades."""
    return [
        {
            "id": PLAYBOOK,
            "name": "London sweep",
            "description": "Fade a sweep of the London low.",
            "context": "London range is set and New York opens above its low.",
            "entry": "The first five minute close back inside the range.",
            "invalidation": "A close below the swept low.",
            "management": "Stop to entry at 1R.",
            "archived": False,
            "checks": [
                {"id": CHECKS[0], "label": "London low swept"},
                {"id": CHECKS[1], "label": "News clear for 30 minutes"},
            ],
        }
    ]


def journal_routine() -> list[Json]:
    return [
        {"id": ROUTINE[0], "label": "Mark overnight highs and lows", "archived": False},
        {"id": ROUTINE[1], "label": "Review all closed trades", "archived": False},
    ]


def journal_days() -> dict[str, Json]:
    """What is written on each date, by date: `done` holds the ids of the routine items
    checked off."""
    return {
        JOURNAL_DAY: {
            "premarket": "CPI at 13:30. No trades five minutes either side.",
            "debrief": "",
            "saved_at": "2026-12-17T08:05:00.000Z",
            "done": [ROUTINE[0]],
            "rules": [
                {
                    "at": "2026-12-17T14:02:11.000Z",
                    "text": "Auto breakeven rule moved XAUUSD SL",
                    "trade": WON_TRADE,
                }
            ],
        }
    }


def journal_trade(account: str, trade_id: str, **changes: Any) -> Json:
    """A trade in full on the mock account, as GET /v1/journal/trades/{trade} answers it: a gold
    long that won, not reviewed, unless `changes` say otherwise."""
    trade: Json = {
        "id": trade_id,
        "account": {
            "id": JOURNAL_ACCOUNT,
            "account_id": account,
            "name": "ExampleBroker-Demo \u00b7 5058427372",
            "server": "ExampleBroker-Demo",
            "login": 5058427372,
            "platform": "mt5",
            "currency": "USD",
            "environment": "demo",
            "removed": False,
        },
        "symbol": "XAUUSD",
        "side": "long",
        "status": "closed",
        "volume": 0.1,
        "volume_open": 0,
        "opened_at": "2026-12-17T13:32:00.000Z",
        "closed_at": "2026-12-17T14:47:00.000Z",
        "hold_ms": 4500000,
        "session": "NY Open",
        "entry_price": 2642.4,
        "exit_price": 2649.65,
        "net": 71.8,
        "fees": -0.7,
        "currency": "USD",
        "return_fraction": 0.00718,
        "risk": 30,
        "risk_source": "auto",
        "r": 71.8 / 30,
        "verified": True,
        "capture": "live",
        "source": {"kind": "manual", "id": None, "text": "Manual"},
        "copy": None,
        "playbook": None,
        "checks": None,
        "grade": None,
        "tags": [],
        "no_mistakes": False,
        "reviewed": False,
        "position": 1284471904,
        "auto_risk": 30,
        "initial_sl": 2639.4,
        "initial_tp": 2651.4,
        "planned_rr": 3,
        "breakeven_price": None,
        "mae": {"price": 2641.35, "money": -10.5, "r": -0.35},
        "mfe": {"price": 2650.95, "money": 85.5, "r": 2.85},
        "estimated_from": None,
        "capture_efficiency": 71.8 / 85.5,
        "fills": [
            _fill(990412771, "2026-12-17T13:32:00.000Z", "buy", "entry", 2642.4, 0),
            _fill(990418203, "2026-12-17T14:47:00.000Z", "sell", "exit", 2649.65, 72.5),
        ],
        "events": [
            {
                "at": "2026-12-17T13:32:00.000Z",
                "kind": "initial_sl",
                "text": "Initial SL captured at 2,639.40",
            },
            {"at": "2026-12-17T14:47:00.000Z", "kind": "closed", "text": "Closed \u00b7 0.10 lot"},
        ],
        "checklist": [],
        "notes": {"thesis": "", "management": "", "takeaway": "", "saved_at": None},
        "copies": [],
    }
    trade.update(changes)
    return trade


def journal_trades(account: str) -> list[Json]:
    """Four USD trades on the mock account: one still open, two that won and one that lost."""
    mistake, _, condition = journal_tags()
    [playbook] = journal_playbooks()
    return [
        journal_trade(
            account,
            OPEN_TRADE,
            symbol="EURUSD",
            status="open",
            volume_open=0.1,
            opened_at="2026-12-17T15:10:00.000Z",
            closed_at=None,
            hold_ms=None,
            entry_price=1.0842,
            exit_price=None,
            net=-0.35,
            fees=-0.35,
            return_fraction=-0.000035,
            risk=20,
            r=-0.35 / 20,
            source={
                "kind": "tradingview",
                "id": "hk_01kc3m9qr1a2b3c4d5e6f7a8b9",
                "text": "TV \u00b7 London Break",
            },
            position=1284480112,
            auto_risk=20,
            initial_sl=1.0822,
            initial_tp=1.0882,
            planned_rr=2,
            mae={"price": 1.0835, "money": -7, "r": -0.35},
            mfe={"price": 1.0849, "money": 7, "r": 0.35},
            capture_efficiency=None,
            fills=[_fill(990420001, "2026-12-17T15:10:00.000Z", "buy", "entry", 1.0842, 0)],
            events=[
                {
                    "at": "2026-12-17T15:10:00.000Z",
                    "kind": "initial_sl",
                    "text": "Initial SL captured at 1.08220",
                }
            ],
        ),
        journal_trade(
            account,
            WON_TRADE,
            playbook={"id": PLAYBOOK, "name": playbook["name"]},
            checks={"done": 2, "total": 2},
            grade="A",
            tags=[condition],
            no_mistakes=True,
            reviewed=True,
            checklist=[{**check, "checked": True} for check in playbook["checks"]],
            notes={
                "thesis": "Swept the London low and closed back inside the range.",
                "management": "Let the rule move the stop.",
                "takeaway": "Wait for the close next time too.",
                "saved_at": "2026-12-17T21:10:04.000Z",
            },
        ),
        journal_trade(
            account,
            LOST_TRADE,
            symbol="EURUSD",
            side="short",
            opened_at="2026-12-16T09:05:00.000Z",
            closed_at="2026-12-16T09:31:00.000Z",
            hold_ms=1560000,
            session="London",
            entry_price=1.0841,
            exit_price=1.0862,
            net=-21.7,
            return_fraction=-0.00217,
            risk=20,
            r=-21.7 / 20,
            tags=[mistake],
            position=1284390771,
            auto_risk=20,
            initial_sl=1.0861,
            initial_tp=1.0801,
            planned_rr=2,
            mae={"price": 1.0863, "money": -22, "r": -1.1},
            mfe={"price": 1.0838, "money": 3, "r": 0.15},
            capture_efficiency=None,
            fills=[
                _fill(990300115, "2026-12-16T09:05:00.000Z", "sell", "entry", 1.0841, 0),
                _fill(990301442, "2026-12-16T09:31:00.000Z", "buy", "exit", 1.0862, -21),
            ],
            events=[
                {
                    "at": "2026-12-16T09:05:00.000Z",
                    "kind": "initial_sl",
                    "text": "Initial SL captured at 1.08610",
                },
                {
                    "at": "2026-12-16T09:31:00.000Z",
                    "kind": "closed",
                    "text": "Closed \u00b7 0.10 lot",
                },
            ],
        ),
        journal_trade(
            account,
            HOSTED_EA_TRADE,
            symbol="EURUSD",
            opened_at="2026-12-15T07:00:00.000Z",
            closed_at="2026-12-15T12:30:00.000Z",
            hold_ms=19800000,
            session="Asia",
            entry_price=1.0801,
            exit_price=1.0831,
            net=29.3,
            return_fraction=0.00293,
            risk=None,
            risk_source=None,
            r=None,
            source={
                "kind": "hosted_ea",
                "id": "3f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f",
                "text": "Hosted EA \u00b7 Grid",
            },
            position=1284210008,
            auto_risk=None,
            initial_sl=None,
            initial_tp=None,
            planned_rr=None,
            mae={"price": 1.0796, "money": -5, "r": None},
            mfe={"price": 1.0835, "money": 34, "r": None},
            capture_efficiency=29.3 / 34,
            fills=[
                _fill(990110530, "2026-12-15T07:00:00.000Z", "buy", "entry", 1.0801, 0),
                _fill(990119021, "2026-12-15T12:30:00.000Z", "sell", "exit", 1.0831, 30),
            ],
            events=[
                {
                    "at": "2026-12-15T12:30:00.000Z",
                    "kind": "closed",
                    "text": "Closed \u00b7 0.10 lot",
                }
            ],
        ),
    ]


def _fill(ticket: int, at: str, side: str, kind: str, price: float, profit: float) -> Json:
    return {
        "ticket": ticket,
        "at": at,
        "side": side,
        "kind": kind,
        "volume": 0.1,
        "price": price,
        "profit": profit,
        "fees": -0.35,
    }


# The calls.


def journal_answer(
    broker: Broker, operation: str, path: dict[str, str], query: dict[str, str], body: Any
) -> Answer | None:
    """The answer to a Journal operation, by its id in the OpenAPI document, or None for one the
    mock doesn't know. The query and body are already checked against the document."""
    if operation == "list_journal_playbooks":
        return 200, {"playbooks": [_playbook(broker, book) for book in broker.journal_playbooks]}
    if operation == "list_journal_tags":
        return 200, {"tags": copy.deepcopy(broker.journal_tags)}
    if operation in ("journal_trade", "update_journal_trade"):
        trade = next((t for t in broker.journal_trades if t["id"] == path["trade"]), None)
        if trade is None:
            return _not_found("trade")
        if operation == "update_journal_trade" and (errors := _review(broker, trade, body)):
            return _invalid(errors)
        return 200, {"trade": copy.deepcopy(trade)}
    if operation not in (
        "list_journal_trades",
        "journal_stats",
        "journal_day",
        "update_journal_day",
    ):
        return None
    if (refusal := _filter_refusal(broker, query)) is not None:
        return refusal
    if operation in ("journal_day", "update_journal_day"):
        return _day(broker, path["date"], query, body)
    trades = _filtered(broker, query)
    if operation == "journal_stats":
        if broker.journal_stats is not None:
            return 200, copy.deepcopy(broker.journal_stats)
        return 200, _stats(trades, query)
    page, per_page = int(query.get("page", 1)), int(query.get("per_page", 25))
    shown = trades[(page - 1) * per_page : page * per_page]
    return 200, {
        "trades": [_summary(trade) for trade in shown],
        "total": len(trades),
        "page": page,
        "per_page": per_page,
        "totals": journal_totals(trades),
    }


def _not_found(what: str) -> Answer:
    return 404, {"error": "not_found", "message": f"There is no such {what}."}


def _invalid(errors: dict[str, str]) -> Answer:
    named = {field: [message] for field, message in errors.items()}
    return 422, {"error": "invalid", "message": next(iter(errors.values())), "errors": named}


def _filter_refusal(broker: Broker, query: dict[str, str]) -> Answer | None:
    """The refusal of a filter that isn't the workspace's (404) or isn't valid (422)."""
    account = query.get("account")
    kept = {trade["account"][name] for trade in broker.journal_trades for name in _ACCOUNT_IDS}
    if account is not None and account not in {broker.account["id"], JOURNAL_ACCOUNT, *kept}:
        return _not_found("account")
    playbook = query.get("playbook", "none")
    if playbook != "none" and all(book["id"] != playbook for book in broker.journal_playbooks):
        return _not_found("playbook")
    if "tag" in query and all(tag["id"] != query["tag"] for tag in broker.journal_tags):
        return _not_found("tag")
    errors: dict[str, str] = {}
    for name in ("from", "to"):
        if name in query and not _is_date(query[name]):
            errors[name] = "Use a date such as 2026-12-17."
    try:
        ZoneInfo(query.get("tz", "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        errors["tz"] = "Use a time zone such as Europe/London."
    return _invalid(errors) if errors else None


_ACCOUNT_IDS = ("id", "account_id")


def _is_date(text: str) -> bool:
    try:
        return date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


def _counted_at(trade: Json) -> str:
    """When a trade counts: its close, or its open while it is open."""
    return trade["closed_at"] or trade["opened_at"]


def _local_date(at: str, query: dict[str, str]) -> str:
    moment = datetime.fromisoformat(at.replace("Z", "+00:00"))
    return moment.astimezone(ZoneInfo(query.get("tz", "UTC"))).date().isoformat()


def journal_outcome(trade: Json) -> str:
    if trade["status"] == "open":
        return "open"
    net = round(trade["net"], 2)
    return "win" if net > 0 else "loss" if net < 0 else "breakeven"


def _filtered(broker: Broker, query: dict[str, str]) -> list[Json]:
    """The trades that pass the filters, newest first."""

    def passes(trade: Json) -> bool:
        playbook = trade["playbook"]["id"] if trade["playbook"] else "none"
        source = trade["source"]
        day = _local_date(_counted_at(trade), query)
        text = [trade["symbol"], *(tag["name"] for tag in trade["tags"])]
        text += [trade["playbook"]["name"]] if trade["playbook"] else []
        text += [trade["notes"][name] for name in ("thesis", "management", "takeaway")]
        has = {
            "account": lambda wanted: wanted in [trade["account"][name] for name in _ACCOUNT_IDS],
            "currency": lambda wanted: wanted == trade["currency"],
            "symbol": lambda wanted: wanted == trade["symbol"],
            "side": lambda wanted: wanted == trade["side"],
            "outcome": lambda wanted: wanted == journal_outcome(trade),
            "playbook": lambda wanted: wanted == playbook,
            "tag": lambda wanted: wanted in [tag["id"] for tag in trade["tags"]],
            "source": lambda wanted: (
                wanted in (source["kind"], f"{source['kind']}:{source['id'] or 'unnamed'}")
            ),
            "review": lambda wanted: (wanted == "reviewed") == trade["reviewed"],
            "from": lambda wanted: day >= wanted,
            "to": lambda wanted: day <= wanted,
            "q": lambda wanted: wanted.lower() in "\n".join(text).lower(),
        }
        return all(test(query[name]) for name, test in has.items() if name in query)

    trades = [trade for trade in broker.journal_trades if passes(trade)]
    return sorted(trades, key=lambda trade: (_counted_at(trade), trade["id"]), reverse=True)


def _summary(trade: Json) -> Json:
    """The trade as lists show it."""
    kept = {name: value for name, value in trade.items() if name not in DETAIL_FIELDS}
    return copy.deepcopy(kept)


def _closed(trades: list[Json]) -> list[Json]:
    return [trade for trade in trades if trade["status"] == "closed"]


def _net(trades: list[Json], currencies: list[str]) -> float | None:
    """The trades' net, or None when the figures use more than one currency."""
    return round(sum(trade["net"] for trade in trades), 2) if len(currencies) < 2 else None


def _currencies(trades: list[Json]) -> list[str]:
    return sorted({trade["currency"] for trade in trades})


def journal_totals(trades: list[Json]) -> Json:
    """The figures of the closed trades among these: money only in one currency, R only over the
    trades with a risk."""
    closed = _closed(trades)
    currencies = _currencies(closed)
    is_money = len(currencies) < 2
    won = [trade for trade in closed if journal_outcome(trade) == "win"]
    lost = [trade for trade in closed if journal_outcome(trade) == "loss"]
    gross_win, gross_loss = _net(won, currencies), _net(lost, currencies)
    sized = [trade["r"] for trade in closed if trade["r"] is not None]
    followed = [t["checks"]["done"] / t["checks"]["total"] for t in closed if t["checks"]]
    is_one_account = len({trade["account"]["id"] for trade in closed}) == 1
    return {
        "trades": len(closed),
        "wins": len(won),
        "losses": len(lost),
        "breakeven": len(closed) - len(won) - len(lost),
        "currency": currencies[0] if len(currencies) == 1 else None,
        "currencies": currencies,
        "net": _net(closed, currencies),
        "gross_win": gross_win,
        "gross_loss": gross_loss,
        "fees": round(sum(trade["fees"] for trade in closed), 2) if is_money else None,
        "return_fraction": (
            sum(trade["return_fraction"] or 0 for trade in closed) if is_one_account else None
        ),
        "win_rate": len(won) / len(closed) if closed else None,
        "profit_factor": gross_win / -gross_loss if gross_win is not None and gross_loss else None,
        "total_r": sum(sized) if sized else None,
        "avg_r": sum(sized) / len(sized) if sized else None,
        "sized": len(sized),
        "adherence": sum(followed) / len(followed) if followed else None,
        "graded": len(followed),
        "with_playbook": sum(trade["playbook"] is not None for trade in closed),
        "unreviewed": sum(not trade["reviewed"] for trade in closed),
    }


def _stats(trades: list[Json], query: dict[str, str]) -> Json:
    """The statistics of the closed trades. The ratios that need 10 days of trades are None."""
    closed = _closed(trades)
    currencies = _currencies(closed)
    first = min((_local_date(_counted_at(trade), query) for trade in trades), default=TODAY)

    def breakdown(name_of: Any) -> list[Json]:
        groups: dict[tuple[str, str], list[Json]] = {}
        for trade in closed:
            groups.setdefault(name_of(trade), []).append(trade)
        rows: list[Json] = []
        for (key, label), group in groups.items():
            totals = journal_totals(group)
            figures = {name: totals[name] for name in ("trades", "win_rate", "profit_factor")}
            net = _net(group, currencies)
            small = len(group) < 10
            row = {"key": key, "label": label, **figures, "small_sample": small, "net": net}
            rows.append({**row, "r": totals["total_r"]})
        return rows

    def source(trade: Json) -> tuple[str, str]:
        kind, source_id, text = (trade["source"][name] for name in ("kind", "id", "text"))
        return (kind if source_id is None else f"{kind}:{source_id}"), text

    mistakes = {t["id"]: t["name"] for tr in closed for t in tr["tags"] if t["kind"] == "mistake"}
    tagged = {i: [tr for tr in closed if i in [t["id"] for t in tr["tags"]]] for i in mistakes}
    hour = 3_600_000
    holds = [
        ("<15m", 0, hour // 4),
        ("15m to 1h", hour // 4, hour),
        ("1h to 4h", hour, 4 * hour),
        ("4h+", 4 * hour, float("inf")),
    ]
    held = {
        label: [trade for trade in closed if low <= trade["hold_ms"] < high]
        for label, low, high in holds
    }
    return {
        "from": query.get("from", first),
        "to": query.get("to", TODAY),
        "totals": journal_totals(closed),
        "sources": breakdown(source),
        "sessions": [
            {"name": name, "net": _net([t for t in closed if t["session"] == name], currencies)}
            for name in ("Asia", "London", "NY Open", "NY Afternoon")
        ],
        "symbols": breakdown(lambda trade: (trade["symbol"], trade["symbol"])),
        "mistakes": [
            {"id": i, "name": name, "trades": len(tagged[i]), "net": _net(tagged[i], currencies)}
            for i, name in mistakes.items()
        ],
        "holds": [
            {"label": label, "net": _net(group, currencies), "trades": len(group)}
            for label, group in held.items()
        ],
        "ratios": {"sharpe": None, "sortino": None, "recovery": _recovery(closed, currencies)},
    }


def _recovery(closed: list[Json], currencies: list[str]) -> float | None:
    """Net over the deepest drawdown, or None without a drawdown."""
    net = peak = deepest = 0.0
    for trade in sorted(closed, key=_counted_at):
        net += trade["net"]
        peak = max(peak, net)
        deepest = max(deepest, peak - net)
    return net / deepest if deepest and len(currencies) < 2 else None


def _playbook(broker: Broker, playbook: Json) -> Json:
    """A playbook with the figures of the trades that used it."""
    used = [
        t for t in broker.journal_trades if t["playbook"] and t["playbook"]["id"] == playbook["id"]
    ]
    checked = [trade for trade in used if trade["checks"]]
    followed = [t for t in checked if t["checks"]["done"] == t["checks"]["total"]]
    broken = [t for t in checked if t["checks"]["done"] < t["checks"]["total"]]
    return {
        **copy.deepcopy(playbook),
        "totals": journal_totals(used),
        "followed": journal_totals(followed),
        "broken": journal_totals(broken),
    }


def _review(broker: Broker, trade: Json, change: Json) -> dict[str, str]:
    """Make a review's changes to the trade, or answer each field's error and change nothing."""
    errors: dict[str, str] = {}
    playbooks = {book["id"]: book for book in broker.journal_playbooks}
    tags = {tag["id"]: tag for tag in broker.journal_tags}
    before = trade["playbook"]["id"] if trade["playbook"] else None
    playbook_id = change.get("playbook", before)
    if playbook_id is not None and playbook_id not in playbooks:
        errors["playbook"] = "That playbook isn't in this workspace."
    checklist = trade["checklist"]
    if playbook_id != before or not checklist:
        items = playbooks[playbook_id]["checks"] if playbook_id in playbooks else []
        checklist = [{**item, "checked": False} for item in items]
    checks: dict[str, bool] = change.get("checks", {})
    if set(checks) - {item["id"] for item in checklist}:
        errors["checks"] = "One of the checks isn't this playbook's."
    if set(change.get("tags", [])) - set(tags):
        errors["tags"] = "One of the tags isn't in this workspace."
    risk = change.get("risk")
    if risk is not None and not 0 < risk <= 1e12:
        errors["risk"] = "Risk must be more than 0 and at most 1,000,000,000,000."
    if change.get("reviewed") and trade["status"] == "open":
        errors["reviewed"] = "Only closed trades can be reviewed."
    for name, text in change.get("notes", {}).items():
        if len(text or "") > MAX_NOTE:
            errors[f"notes.{name}"] = "A note is at most 10,000 characters."
    if errors:
        return errors

    if playbook_id != before:
        book = playbooks.get(playbook_id)
        trade["playbook"] = book and {"id": book["id"], "name": book["name"]}
        trade["checks"], trade["checklist"] = None, []
    if "checks" in change and playbook_id is not None:
        trade["checklist"] = [
            {**item, "checked": checks.get(item["id"], item["checked"])} for item in checklist
        ]
        done = sum(item["checked"] for item in trade["checklist"])
        trade["checks"] = {"done": done, "total": len(checklist)}
    if "tags" in change:
        chosen = [tags[tag] for tag in set(change["tags"])]
        trade["tags"] = sorted(chosen, key=lambda tag: tag["name"])
        if any(tag["kind"] == "mistake" for tag in chosen):
            trade["no_mistakes"] = False
    if "no_mistakes" in change:
        trade["no_mistakes"] = change["no_mistakes"]
        if change["no_mistakes"]:
            trade["tags"] = [tag for tag in trade["tags"] if tag["kind"] != "mistake"]
    if "risk" in change:
        trade["risk"] = trade["auto_risk"] if risk is None else risk
        source = "edited" if risk is not None else "auto"
        trade["risk_source"] = None if trade["risk"] is None else source
        trade["r"] = None if trade["risk"] is None else trade["net"] / trade["risk"]
    if notes := {name: text or "" for name, text in change.get("notes", {}).items()}:
        trade["notes"].update(notes, saved_at=SAVED_AT)
    for name in ("grade", "reviewed"):
        if name in change:
            trade[name] = change[name]
    return {}


def _day(broker: Broker, day: str, query: dict[str, str], change: Json | None) -> Answer:
    """One date, after writing `change` to it if there is one."""
    ahead = date.fromisoformat(TODAY) + timedelta(days=365)
    if not _is_date(day):
        return _invalid({"date": "Use a date such as 2026-12-17."})
    if change is not None and not "2000-01-01" <= day <= ahead.isoformat():
        return _invalid({"date": "Use a date from 2000-01-01 to a year ahead of today."})
    empty: Json = {"premarket": "", "debrief": "", "saved_at": None, "done": [], "rules": []}
    written = broker.journal_days.get(day, empty)
    if change is not None:
        routine: dict[str, bool] = change.get("routine", {})
        if set(routine) - {item["id"] for item in broker.journal_routine}:
            return _invalid({"routine": "One of the routine checks isn't in this workspace."})
        notes = {name: change[name] or "" for name in ("premarket", "debrief") if name in change}
        for name, text in notes.items():
            if len(text) > MAX_NOTE:
                return _invalid({name: "A note is at most 10,000 characters."})
        done = {item: True for item in written["done"]} | routine
        written = {**written, **notes, "done": [item for item, checked in done.items() if checked]}
        if notes:
            written["saved_at"] = SAVED_AT
        broker.journal_days[day] = written
    # The trades that closed on it, in that order.
    trades = _closed(_filtered(broker, {**query, "from": day, "to": day}))[::-1]
    return 200, {
        "day": {
            "date": day,
            "totals": journal_totals(trades),
            "trades": [_summary(trade) for trade in trades],
            "routine": [
                {**item, "done": item["id"] in written["done"]} for item in broker.journal_routine
            ],
            "notes": {name: written[name] for name in ("premarket", "debrief", "saved_at")},
            "rules": copy.deepcopy(written["rules"]),
        }
    }
