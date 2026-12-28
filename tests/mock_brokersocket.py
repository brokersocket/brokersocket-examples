"""A local mock of the Brokersocket API and a TradingView hook.

The examples run against it as they are, with BROKERSOCKET_BASE_URL pointing here and a made-up key.
It keeps one demo account's positions, pending orders, deals and trade requests (an MT5 account,
or an MT4 or cTrader one with `broker.use_platform(...)`), closes all positions (with or without
`cancel_pending`), lists the workspace's copiers and webhooks (GET /v1/copiers and GET
/v1/webhooks), lists an account's rules, their status and a preview (GET /v1/rules, GET
/v1/rules/status and POST /v1/rules/preview), and opens the account's price stream (a WebSocket at
/v1/accounts/{account}/prices/stream). It also answers every Journal call (/v1/journal, in
mock_journal.py) and every Hosted EA call (/v1/ea, in mock_hosted_eas.py), with the compile, upload
and download services the Hosted EA helpers use, under /mock-services on the same address. It
answers the Partner API reads the partner examples make (capacity, broker servers, accounts and
webhooks) under /mock-partners on the same address, with its own partner key (mock_partners.py).

It answers the calls the examples make the way the docs at docs.brokersocket.com describe, and
checks the shape of every request body and every answer against the API's OpenAPI document
(tests/openapi.json, written by tests/snapshot_openapi.py), so its fields and states can't drift
from the API's without a test failing. That checks shapes, not behaviour: what the mock does with a
call is modelled on the docs and the engine. The services aren't in that document: the mock checks
that each gets its own grant and never the API key, and that each file is the one declared. The
Partner API isn't in that document either: its answers follow the partner docs and the SDK's types.

Tests change the account through `broker` before an example runs (its trade mode, a symbol's
filling modes, what the next trade answers) and read `calls` afterwards: every call the example
made (refused ones too, such as a 401 without the key), with the journal files as they were when
each trade call arrived. A price stream sends what the test put in `broker.stream_scripts`, and
`streams` keeps what each one opened with, received and how it closed. Service calls are in `calls`
too, a compile's `body` being its sources and entry file and an upload's the file's bytes. Anything
that shouldn't have been sent, or that the mock can't answer, is in `problems`, which fails the
test.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import math
import pathlib
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aiohttp import web
from brokersocket.types import (
    PartnerAccount,
    PartnerCapacity,
    PartnerServer,
    PartnerWebhook,
)
from jsonschema import Draft202012Validator
from mock_hosted_eas import (
    COMPILED_PROGRAM,
    SERVICES_PATH,
    EaServices,
    ea_data_files,
    ea_logs,
    eligible_accounts,
    hosted_accounts,
    hosted_ea_answer,
    service_answer,
    service_body,
)
from mock_journal import (
    journal_answer,
    journal_days,
    journal_playbooks,
    journal_routine,
    journal_tags,
    journal_trades,
)
from mock_partners import (
    PARTNERS_PATH,
    partner_accounts,
    partner_answer,
    partner_capacity,
    partner_servers,
    partner_webhooks,
)
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

KEY = "bsk_mock0000000000000000000000000000000000000"
ACCOUNT = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"
HOOK_PATH = "/t/hk_mock0000000000/whk_mock0000000000000000"
RESERVED_MAGIC = 2**52
# The workspace's APIs the mock answers beside the account's, served by the control plane.
CONTROL_PATHS = (
    "/v1/copiers",
    "/v1/webhooks",
    "/v1/rules",
    "/v1/rules/status",
    "/v1/rules/preview",
)
# The APIs the mock answers whole: every operation the document has under these.
CONTROL_PREFIXES = ("/v1/journal/", "/v1/ea/")
PRICE_STREAM_PATH = f"/v1/accounts/{ACCOUNT}/prices/stream"
# The most symbols a price stream watches.
STREAM_MAX_SYMBOLS = 50

Json = dict[str, Any]

OPENAPI = json.loads((pathlib.Path(__file__).parent / "openapi.json").read_text())
_REGISTRY = Registry().with_resource(
    "urn:openapi", Resource.from_contents(OPENAPI, default_specification=DRAFT202012)
)

RETCODES = {
    10008: "TRADE_RETCODE_PLACED",
    10009: "TRADE_RETCODE_DONE",
    10010: "TRADE_RETCODE_DONE_PARTIAL",
    10013: "TRADE_RETCODE_INVALID",
    10014: "TRADE_RETCODE_INVALID_VOLUME",
    10015: "TRADE_RETCODE_INVALID_PRICE",
    10018: "TRADE_RETCODE_MARKET_CLOSED",
    10030: "TRADE_RETCODE_INVALID_FILL",
}

# An MT5 order or close without type_filling takes its symbol's mode, and is refused (422
# filling_unavailable) with nothing sent when the symbol leaves a market deal no mode to use.
NO_FILLING = (
    "The symbol leaves no filling mode to pick: market execution with neither fok nor ioc "
    "allowed. Nothing was sent: name type_filling."
)
# cTrader fills a market order or a close immediate or cancel only: `ioc` when left out, and any
# other mode is refused (422 not_supported_on_ctrader) before anything is recorded or sent.
CTRADER_FILLING = "cTrader fills orders immediate or cancel (ioc) only"

# The filling modes each platform's symbols list: MT5's are each symbol's own (the docs' EURUSD
# lists ioc), MT4 has none, and cTrader lists only ioc. Every platform the API document lists must
# be here (tests/test_mock.py checks), so a new platform can't go untested.
PLATFORM_FILLING_MODES: dict[str, list[str]] = {"mt5": ["ioc"], "mt4": [], "ctrader": ["ioc"]}

# On MT4 accounts a result also carries MT4's own error for its retcode: (code, text).
MT4_ERRORS = {
    10008: (0, "no error"),
    10009: (0, "no error"),
    10010: (0, "no error"),
    10013: (3, "invalid trade parameters"),
    10014: (131, "invalid trade volume"),
    10015: (129, "invalid price"),
    10018: (132, "market is closed"),
}

# On cTrader accounts a broker's refusal also carries cTrader's own error for its retcode:
# (ctrader_error, ctrader_error_text).
CTRADER_ERRORS = {
    10018: ("MARKET_CLOSED", "Market is closed"),
}

STATUS_FOR_STATE = {
    "completed": 200,
    "placed": 200,
    "partial": 200,
    "executed": 200,
    "rejected": 422,
    "pending": 202,
    "unknown": 202,
    "not_sent": 503,
    "not_executed": 409,
}


def _pointer(*parts: str) -> str:
    return "/".join(part.replace("~", "~0").replace("/", "~1") for part in parts)


def _validator(pointer: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"urn:openapi#/{pointer}"}, registry=_REGISTRY)


def schema_errors(template: str, method: str, status: int, body: Any) -> list[str]:
    """How an answer differs from what the OpenAPI document says that operation answers."""
    operation = OPENAPI["paths"][template][method.lower()]
    if str(status) not in operation["responses"]:
        return [f"{method} {template} doesn't answer {status}"]
    if isinstance(body, bytes):  # a file, whose content has no shape to check
        is_file = "application/octet-stream" in operation["responses"][str(status)]["content"]
        return [] if is_file else [f"{method} {template} doesn't answer a file"]
    pointer = _pointer(
        "paths",
        template,
        method.lower(),
        "responses",
        str(status),
        "content",
        "application/json",
        "schema",
    )
    return [error.message for error in _validator(pointer).iter_errors(body)]


def body_errors(template: str, method: str, body: Any) -> list[str]:
    """How a request body differs from the operation's documented body."""
    pointer = _pointer(
        "paths", template, method.lower(), "requestBody", "content", "application/json", "schema"
    )
    return [error.message for error in _validator(pointer).iter_errors(body)]


def query_errors(template: str, method: str, query: dict[str, str]) -> list[str]:
    """How a query differs from the operation's documented parameters."""
    documented = OPENAPI["paths"][template][method.lower()].get("parameters", [])
    parameters = {given["name"]: given for given in documented if given["in"] == "query"}
    errors = [f"there is no {name} parameter" for name in query if name not in parameters]
    for name, parameter in parameters.items():
        if name not in query:
            errors += [f"{name} is required"] if parameter.get("required") else []
            continue
        schema, value = parameter["schema"], query[name]
        if schema["type"] in ("integer", "boolean"):  # a query's are text: 25, true
            with contextlib.suppress(json.JSONDecodeError):
                value = json.loads(value)
        validator = Draft202012Validator(schema)
        errors += [f"{name}: {error.message}" for error in validator.iter_errors(value)]
    return errors


def symbol_spec(name: str = "EURUSD", **changes: Any) -> Json:
    """A symbol as GET /symbols/{symbol} answers, from the docs' example."""
    spec: Json = {
        "available": True,
        "contract_size": 100000,
        "currency_base": "EUR",
        "currency_margin": "EUR",
        "currency_profit": "USD",
        "description": "Euro vs US Dollar",
        "digits": 5,
        "execution": "market",
        "execution_mode": 2,
        "expiration_mode": 15,
        "expirations": ["gtc", "day", "specified", "specified_day"],
        "filling_mode": 2,
        "filling_modes": ["ioc"],
        "freeze_level": 0,
        "name": name,
        "order_mode": 127,
        "order_types": ["market", "limit", "stop", "stop_limit", "sl", "tp", "close_by"],
        "point": 0.00001,
        "stops_level": 0,
        "tick_size": 0.00001,
        "tick_value": 1,
        "trade_mode": 4,
        "trading": "full",
        "volume_max": 500,
        "volume_min": 0.01,
        "volume_step": 0.01,
    }
    spec.update(changes)
    return spec


def empty_sent() -> Json:
    """MT5's MqlTradeRequest with its empty values."""
    return {
        "action": "deal",
        "comment": "",
        "deviation": 0,
        "expiration": 0,
        "magic": 0,
        "order": 0,
        "position": 0,
        "position_by": 0,
        "price": 0,
        "sl": 0,
        "stoplimit": 0,
        "symbol": "",
        "tp": 0,
        "type": "buy",
        "type_filling": "fok",
        "type_time": "gtc",
        "volume": 0,
    }


@dataclass
class Call:
    """One call an example made."""

    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]  # names in lower case
    body: Any
    status: int = 0
    answer: Any = None
    journal: str | None = None  # the journal file as it was when a trade call arrived
    account: Json | None = None  # the account as it was when a trade call arrived

    @property
    def key(self) -> str | None:
        return self.headers.get("idempotency-key")

    @property
    def is_trade(self) -> bool:
        return (
            self.method in ("POST", "PATCH", "DELETE")
            and "/v1/accounts/" in self.path
            and (
                self.path.endswith("/orders")
                or "/orders/" in self.path
                or "/positions/" in self.path
            )
        )


@dataclass
class PriceStream:
    """One price stream an example opened: what it asked for, what the mock sent and received,
    and the close code (the example's own when it closed the stream, else the mock's)."""

    symbols: list[str]
    sent: list[Json] = field(default_factory=list[Json])
    received: list[Any] = field(default_factory=list[Any])
    close_code: int | None = None


@dataclass
class Broker:
    """The account behind the mock, and how it answers. Tests change it before a run."""

    account: Json = field(
        default_factory=lambda: {
            "balance": 10000,
            "company": "Example Broker Ltd",
            "connected": True,
            "credit": 0,
            "currency": "USD",
            "equity": 10000,
            "id": ACCOUNT,
            "kill_switch": {"deviation": None, "engaged": False, "locks": [], "since": None},
            "leverage": 500,
            "login": 5058427372,
            "margin": 0,
            "margin_free": 10000,
            "margin_mode": "hedging",
            "platform": "mt5",
            "read_only": False,
            "server": "ExampleBroker-Demo",
            # Broker server time, which is neither UTC nor this machine's clock: an example that
            # used either would ask for the wrong history range.
            "server_time": 1794067825,
            "status": "connected",
            "trade_allowed": True,
            "trade_mode": "demo",
        }
    )
    symbols: dict[str, Json] = field(default_factory=lambda: {"EURUSD": symbol_spec()})
    # Each symbol's prices, (bid, ask): each tick read moves one along, then stays on the last.
    prices: dict[str, list[tuple[float, float]]] = field(
        default_factory=lambda: {"EURUSD": [(1.0841, 1.08412)]}
    )
    price_index: dict[str, int] = field(default_factory=dict[str, int])
    positions: list[Json] = field(default_factory=list[Json])
    orders: list[Json] = field(default_factory=list[Json])
    deals: list[Json] = field(default_factory=list[Json])
    history_orders: list[Json] = field(default_factory=list[Json])
    requests: dict[str, Json] = field(default_factory=dict[str, Json])
    keys: dict[str, str] = field(default_factory=dict[str, str])
    # How the next trade calls answer, in order. Empty means "fill".
    # - "fill", "partial" (about half filled), "placed" (taken, no deal: an order waits), "reject"
    # - "pending" (pending, then completed on the request's second lookup), "pending_forever";
    #   "placed+pending_forever" and the like hold a request that settles as the first part
    # - "lost": 503 engine_unavailable on every attempt, nothing recorded, so the outcome is unknown
    # - "executed_then_lost": executed and recorded, but the first answer is a 503; the same key
    #   then finds the request
    plan: list[str] = field(default_factory=list[str])
    # Lookups of a pending request left before it settles.
    settles_after: dict[str, int] = field(default_factory=dict[str, int])
    # What the next closes realised: "known" (every closing deal is known, so the totals are
    # given), "pending" (the broker hasn't reported them all yet) or "unknown".
    realised: str = "known"
    # Closing all positions: what each Idempotency-Key's first call read and sent.
    sweeps: dict[str, Json] = field(default_factory=dict[str, Json])
    # How many of the next closes and cancellations a close-all makes reach nothing (the call
    # ran out of time first, `deadline_reached`): they are listed in `failed` or `cancel_failed`.
    sweep_failures: int = 0
    # False: the account's terminal isn't running, so calls that need it answer 503
    # account_not_connected (the account itself and the kill switch still answer).
    terminal_running: bool = True
    # A history range longer than this many seconds answers 422 range_too_large.
    longest_range: int = 40 * 86400
    # Pending requests' outcomes, applied when they settle.
    held: dict[str, tuple[Json, Json | None]] = field(
        default_factory=dict[str, tuple[Json, Json | None]]
    )
    # Changes to the account applied after it has been read this many times: (reads, changes).
    # For an account that changes under a running example.
    account_changes_after: tuple[int, Json] | None = None
    account_reads: int = 0
    next_ticket: int = 881402400
    next_request: int = 1
    # The workspace's copiers and webhooks, as GET /v1/copiers and GET /v1/webhooks answer them.
    copiers: list[Json] = field(default_factory=lambda: copier_summaries())
    webhooks: list[Json] = field(default_factory=lambda: webhook_list())
    # The workspace's rules, as GET /v1/rules lists them, and the meters GET /v1/rules/status
    # reports for them. False `rules_answered` is an account whose host did not answer.
    rules: list[Json] = field(default_factory=lambda: rule_summaries())
    rule_meters: dict[str, list[Json]] = field(default_factory=lambda: default_rule_meters())
    rules_answered: bool = True
    # What POST /v1/rules/preview answers besides its summary.
    preview_warnings: list[str] = field(default_factory=list[str])
    preview_errors: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    # What each price stream sends after its `connected` message, one script per stream in the
    # order they open: messages, then a close code (an int) to close it with. A stream whose
    # script has no close code, or with no script left, stays open sending nothing more.
    stream_scripts: list[list[Json | int]] = field(default_factory=list[list[Json | int]])
    # The Journal's trades in full, in any order: lists leave out their details and sort them. The
    # totals, statistics and playbook figures are worked out from them. `mock_journal.journal_trade`
    # makes another.
    journal_trades: list[Json] = field(default_factory=lambda: journal_trades(ACCOUNT))
    # What GET /v1/journal/stats answers instead of the statistics of the trades.
    journal_stats: Json | None = None
    journal_playbooks: list[Json] = field(default_factory=lambda: journal_playbooks())
    journal_tags: list[Json] = field(default_factory=lambda: journal_tags())
    # The workspace's daily routine, and what is written on each date (`mock_journal.journal_days`).
    journal_routine: list[Json] = field(default_factory=lambda: journal_routine())
    journal_days: dict[str, Json] = field(default_factory=lambda: journal_days())
    # The accounts that host EAs, as GET /v1/ea/accounts/{account} answers them, and those that
    # could. The first EA attached to an eligible account with can_attach_now makes it a hosted one.
    hosted_accounts: list[Json] = field(default_factory=lambda: hosted_accounts(ACCOUNT))
    eligible_accounts: list[Json] = field(default_factory=lambda: eligible_accounts())
    # The terminal's log lines by kind (experts, journal), oldest first, whatever the account.
    ea_logs: dict[str, list[Json]] = field(default_factory=lambda: ea_logs())
    # Each hosted account's data files: their bytes by path.
    ea_data_files: dict[str, dict[str, bytes]] = field(
        default_factory=lambda: ea_data_files(ACCOUNT)
    )
    # True: the hosted accounts aren't paid for. They read as billing_hold with a payment_due, and
    # the changes that could start an EA or bring files (upload grants too) answer 402
    # payment_required.
    eas_unpaid: bool = False
    # How many of the next compiles find an error in the source (status "failed", with diagnostics).
    compile_failures: int = 0
    # The program every compile that works makes, and fields of its answer to change, such as
    # {"dll_import": True}.
    compiled_program: bytes = COMPILED_PROGRAM
    compiled_changes: Json = field(default_factory=dict[str, Any])
    # The compile and upload grants and download links given out.
    ea_services: EaServices = field(default_factory=EaServices)
    # The partner organization's capacity, broker servers by platform, accounts and webhooks,
    # as the Partner API answers them (mock_partners.py).
    partner_capacity: PartnerCapacity = field(default_factory=lambda: partner_capacity())
    partner_servers: dict[str, list[PartnerServer]] = field(
        default_factory=lambda: partner_servers()
    )
    partner_accounts: list[PartnerAccount] = field(default_factory=lambda: partner_accounts())
    partner_webhooks: list[PartnerWebhook] = field(default_factory=lambda: partner_webhooks())

    def use_platform(self, platform: str) -> None:
        """Make the account an MT5, MT4 or cTrader one, its symbols listing that platform's
        filling modes."""
        self.account["platform"] = platform
        for symbol in self.symbols.values():
            symbol["filling_modes"] = list(PLATFORM_FILLING_MODES[platform])


class MockBrokersocket:
    """The mock server, on its own thread and event loop."""

    def __init__(self) -> None:
        self.broker = Broker()
        self.calls: list[Call] = []
        self.hook_posts: list[Json] = []
        self.streams: list[PriceStream] = []
        self.problems: list[str] = []  # answers or bodies that don't match the API document
        # Where the example keeps its journal (*-journal.jsonl), read when a trade call arrives.
        self.journal_dir: pathlib.Path | None = None
        self.start_positions: list[Json] = []
        self.start_account: Json = {}
        self.lock = threading.Lock()
        self.loop = asyncio.new_event_loop()
        self.runner: web.AppRunner | None = None
        self.port = 0
        ready = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(ready,), daemon=True)
        self.thread.start()
        if not ready.wait(10):
            raise RuntimeError("the mock didn't start")

    # Lifecycle.

    def _run(self, ready: threading.Event) -> None:
        asyncio.set_event_loop(self.loop)
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._handle)
        self.runner = web.AppRunner(app)
        self.loop.run_until_complete(self.runner.setup())
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        self.loop.run_until_complete(site.start())
        server = site._server  # pyright: ignore[reportPrivateUsage]
        assert server is not None
        self.port = server.sockets[0].getsockname()[1]  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
        ready.set()
        self.loop.run_forever()

    def stop(self) -> None:
        async def close() -> None:
            if self.runner is not None:
                await self.runner.cleanup()

        asyncio.run_coroutine_threadsafe(close(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(10)

    def reset(self) -> None:
        with self.lock:
            self.broker = Broker()
            self.calls = []
            self.hook_posts = []
            self.streams = []
            self.problems = []
            self.journal_dir = None
            self.start_positions = []
            self.start_account = {}

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def hook_url(self) -> str:
        return self.base_url + HOOK_PATH

    @property
    def partners_url(self) -> str:
        return self.base_url + PARTNERS_PATH

    # What tests read.

    def trades(self) -> list[Call]:
        return [call for call in self.calls if call.is_trade]

    def calls_to(self, method: str, suffix: str) -> list[Call]:
        prefix = f"/v1/accounts/{ACCOUNT}"
        return [c for c in self.calls if c.method == method and c.path == prefix + suffix]

    # The router.

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        if request.path == HOOK_PATH and request.method == "POST":
            return await self._hook(request)
        if request.path.endswith("/prices/stream"):
            return await self._price_stream(request)
        if request.path.startswith(f"{PARTNERS_PATH}/"):
            return await self._partners(request)
        if request.path.startswith(f"{SERVICES_PATH}/"):
            return await self._service(request)
        prefix = f"/v1/accounts/{ACCOUNT}"
        control = request.path in CONTROL_PATHS or request.path.startswith(CONTROL_PREFIXES)
        if not control and not request.path.startswith("/v1/accounts/"):
            return self._unsupported(request)
        call = await self._record(request, await _json_body(request))
        # As the gateway: the key first, then the account, which a key that doesn't own it can't
        # tell from one that doesn't exist.
        refusal = _auth_refusal(request.headers.get("Authorization"))
        other_account = request.path != prefix and not request.path.startswith(prefix + "/")
        if refusal is None and not control and other_account:
            refusal = 404, _refusal("no_such_account", "No such account.")
        if refusal is not None:
            call.status, call.answer = refusal
            return self._json(*refusal)
        with self.lock:
            if control:
                template, status, answer = self._control(request.method, request.path, call)
            else:
                template, status, answer = self._route(
                    request.method, request.path[len(prefix) :] or "/", call
                )
            call.status, call.answer = status, answer
            if template is not None:
                for problem in schema_errors(template, request.method, status, answer):
                    self.problems.append(f"{request.method} {request.path} {status}: {problem}")
        return self._json(status, answer)

    async def _service(self, request: web.Request) -> web.Response:
        """A call to the compile, upload or download service, which must never get the API key."""
        call = await self._record(request, await service_body(request))
        with self.lock:
            status, answer, problems = service_answer(
                self.broker,
                request.method,
                request.path,
                request.headers.get("Authorization"),
                call.body,
            )
            if any(KEY in sent for sent in (str(request.rel_url), *request.headers.values())):
                problems.append("a service was sent the API key")
            call.status, call.answer = status, answer
            self.problems += [f"{request.method} {request.path}: {said}" for said in problems]
        return self._json(status, answer)

    async def _partners(self, request: web.Request) -> web.Response:
        """A call to the Partner API, under /mock-partners on the same address, with its own key."""
        call = await self._record(request, await _json_body(request))
        with self.lock:
            answer = partner_answer(
                self.broker,
                request.method,
                request.path.removeprefix(PARTNERS_PATH),
                call.query,
                request.headers.get("Authorization"),
            )
            if answer is not None:
                call.status, call.answer = answer
        if answer is None:
            return self._unsupported(request)
        return self._json(*answer)

    async def _record(self, request: web.Request, body: Any) -> Call:
        """The call as the example made it, kept in `calls` before it is answered."""
        call = Call(
            request.method,
            request.path,
            dict(request.query),
            {
                name.lower(): value
                for name, value in request.headers.items()
                if name.lower() != "authorization"
            },
            body,
        )
        if call.is_trade and self.journal_dir is not None:
            journals = sorted(self.journal_dir.glob("*-journal.jsonl"))
            call.journal = "".join(journal.read_text() for journal in journals)
        with self.lock:
            if call.is_trade:
                call.account = copy.deepcopy(self.broker.account)
            if not self.calls:
                self.start_positions = copy.deepcopy(self.broker.positions)
                self.start_account = copy.deepcopy(self.broker.account)
            self.calls.append(call)
        return call

    def _unsupported(self, request: web.Request) -> web.Response:
        self.problems.append(f"the mock doesn't answer {request.method} {request.path}")
        return self._json(501, {"error": "mock_unsupported", "message": "Not in the mock."})

    @staticmethod
    def _json(status: int, body: Any) -> web.Response:
        if isinstance(body, bytes):
            return web.Response(body=body, status=status, content_type="application/octet-stream")
        return web.json_response(body, status=status)

    def _control(self, method: str, path: str, call: Call) -> tuple[str | None, int, Any]:
        """The workspace's copiers, webhooks, Journal and Hosted EAs, and the rules calls the
        example reads."""
        if path.startswith(CONTROL_PREFIXES):
            return self._documented(method, path, call)
        if path.startswith("/v1/rules"):
            return self._rules(method, path, call)
        if method != "GET":
            self.problems.append(f"the mock doesn't answer {method} {path}")
            return None, 501, {"error": "mock_unsupported", "message": "Not in the mock."}
        if path == "/v1/copiers":
            return path, 200, {"copiers": copy.deepcopy(self.broker.copiers)}
        return path, 200, {"webhooks": copy.deepcopy(self.broker.webhooks)}

    def _documented(self, method: str, path: str, call: Call) -> tuple[str | None, int, Any]:
        """A Journal or Hosted EA call, answered by its operation in the OpenAPI document once its
        query and body match what the document takes."""
        if (found := _operation(method, path)) is not None:
            template, names = found
            operation = OPENAPI["paths"][template][method.lower()]
            problems = query_errors(template, method, call.query)
            if call.body is not None or operation.get("requestBody", {}).get("required"):
                takes_body = "requestBody" in operation
                problems += body_errors(template, method, call.body) if takes_body else ["no body"]
            if problems:
                message = "; ".join(problems)
                self.problems.append(f"{method} {path}: {message}")
                return template, 422, {"error": "invalid", "message": message, "errors": {}}
            known, body = operation["operationId"], copy.deepcopy(call.body)
            answer = journal_answer(self.broker, known, names, call.query, body)
            if answer is None:
                answer = hosted_ea_answer(
                    self.broker, self.base_url, known, names, call.query, body
                )
            if answer is not None:
                return template, *answer
        self.problems.append(f"the mock doesn't answer {method} {path}")
        return None, 501, {"error": "mock_unsupported", "message": "Not in the mock."}

    def _rules(self, method: str, path: str, call: Call) -> tuple[str | None, int, Any]:
        """GET /v1/rules, GET /v1/rules/status and POST /v1/rules/preview, and nothing else."""
        if path == "/v1/rules" and method == "GET":
            if (refusal := self._rules_account_refusal(call)) is not None:
                return path, *refusal
            return path, 200, {"rules": copy.deepcopy(self.broker.rules)}
        if path == "/v1/rules/status" and method == "GET":
            if (refusal := self._rules_account_refusal(call)) is not None:
                return path, *refusal
            account = call.query.get("account")
            if account is None and not self.broker.rules:
                return path, 200, {"accounts": []}
            return path, 200, {"accounts": [self._rule_account_status()]}
        if path == "/v1/rules/preview" and method == "POST":
            problems = body_errors(path, method, call.body)
            if problems:
                self.problems.append(f"{method} {path}: " + "; ".join(problems))
                return path, 422, {"error": "invalid", "message": "; ".join(problems)}
            if call.body["account"] != ACCOUNT:
                return path, 404, _rule_refusal("not_found", "There is no such account.")
            if self.broker.preview_errors:
                preview: Json = {
                    "summary": None,
                    "warnings": copy.deepcopy(self.broker.preview_warnings),
                    "errors": copy.deepcopy(self.broker.preview_errors),
                }
                return path, 200, preview
            summary = next(
                (r["summary"] for r in self.broker.rules if r["template"] == call.body["template"]),
                None,
            )
            if summary is None and call.body["template"] == "daily_loss":
                summary = daily_loss_summary()
            return (
                path,
                200,
                {
                    "summary": copy.deepcopy(summary),
                    "warnings": copy.deepcopy(self.broker.preview_warnings),
                    "errors": {},
                },
            )
        self.problems.append(f"the mock doesn't answer {method} {path}")
        return None, 501, {"error": "mock_unsupported", "message": "Not in the mock."}

    @staticmethod
    def _rules_account_refusal(call: Call) -> tuple[int, Json] | None:
        account = call.query.get("account")
        if account is not None and account != ACCOUNT:
            return 404, _rule_refusal("not_found", "There is no such account.")
        return None

    @staticmethod
    def _rule_lock(rule: Json) -> Json:
        lock = rule["lock"]
        return {
            "source": "rule",
            "rule": rule["id"],
            "name": rule["name"],
            "template": rule["template"],
            "since_ms": _ms_from_rfc3339(lock["locked_at"]),
            "auto_lift_at_ms": (
                None if lock["auto_lift_at"] is None else _ms_from_rfc3339(lock["auto_lift_at"])
            ),
            "flatten": any(
                action["type"] == "flatten"
                for stage in rule["definition"]["stages"]
                for action in stage["then"]
            ),
            "message": lock["message"],
        }

    def _rule_locks(self) -> list[Json]:
        locks: list[Json] = []
        for rule in self.broker.rules:
            if rule["lock"] is not None:
                locks.append(self._rule_lock(rule))
        for lock in self.broker.account["kill_switch"].get("locks", []):
            locks.append(
                {
                    "source": lock["source"],
                    "rule": lock.get("rule"),
                    "name": lock.get("name"),
                    "template": lock.get("template"),
                    "since_ms": lock["since_ms"],
                    "auto_lift_at_ms": lock.get("auto_lift_at_ms"),
                    "flatten": lock["flatten"],
                    "message": lock["message"],
                }
            )
        return locks

    def _rule_account_status(self) -> Json:
        account = self.broker.account
        answered = self.broker.rules_answered
        states = {
            "active": "watching",
            "dry_run": "dry_run",
            "paused": "paused",
            "locked": "locked",
            "attention": "attention",
            "pending": "waiting",
            "suspended": "suspended",
        }
        rules: list[Json] = []
        for rule in self.broker.rules:
            rules.append(
                {
                    "rule": rule["id"],
                    "state": states.get(rule["status"], rule["status"]),
                    "waiting_for": None,
                    "lock": None if rule["lock"] is None else self._rule_lock(rule),
                    "suspended_until_ms": None,
                    "next_reset_ms": (
                        1798131600000 if rule["scope"] == "account" and answered else None
                    ),
                    "meters": (
                        copy.deepcopy(self.broker.rule_meters.get(rule["id"], []))
                        if answered
                        else []
                    ),
                    "managed_positions": 0,
                    "attention": None,
                    "last_run_ms": None,
                }
            )
        if not answered:
            return {
                "account": rule_account_summary(),
                "connected": False,
                "currency": None,
                "balance": None,
                "equity": None,
                "answered": False,
                "kill_switch": None,
                "rules": rules,
            }
        locks = self._rule_locks()
        return {
            "account": rule_account_summary(),
            "connected": bool(account["connected"]),
            "currency": account["currency"],
            "balance": account["balance"],
            "equity": account["equity"],
            "answered": True,
            "kill_switch": {
                "engaged": bool(locks) or bool(account["kill_switch"]["engaged"]),
                "locks": locks,
            },
            "rules": rules,
        }

    def _route(self, method: str, path: str, call: Call) -> tuple[str | None, int, Any]:
        parts = path.strip("/").split("/") if path != "/" else []
        b = self.broker
        t = "/v1/accounts/{account}"
        if not b.terminal_running and parts and parts[0] not in ("requests", "kill-switch"):
            return _template_for(method, parts), 503, _refusal("account_not_connected")
        match method, parts:
            case "GET", []:
                b.account_reads += 1
                if b.account_changes_after and b.account_reads > b.account_changes_after[0]:
                    b.account.update(b.account_changes_after[1])
                return t, 200, copy.deepcopy(b.account)
            case "GET", ["positions"]:
                return t + "/positions", 200, copy.deepcopy(b.positions)
            case "GET", ["orders"]:
                return t + "/orders", 200, copy.deepcopy(b.orders)
            case "GET", ["symbols"]:
                summary = [
                    {
                        k: s[k]
                        for k in (
                            "available",
                            "contract_size",
                            "currency_base",
                            "currency_margin",
                            "currency_profit",
                            "description",
                            "digits",
                            "name",
                            "trading",
                            "volume_max",
                            "volume_min",
                            "volume_step",
                        )
                    }
                    | {"in_market_watch": True, "path": "Forex\\" + s["name"]}
                    for s in b.symbols.values()
                ]
                return t + "/symbols", 200, summary
            case "GET", ["symbols", name]:
                if name not in b.symbols:
                    return t + "/symbols/{symbol}", 404, _refusal("no_such_symbol")
                return t + "/symbols/{symbol}", 200, copy.deepcopy(b.symbols[name])
            case "GET", ["symbols", name, "tick"]:
                if name not in b.symbols:
                    return t + "/symbols/{symbol}/tick", 404, _refusal("no_such_symbol")
                bid, ask = self._next_price(name)
                return t + "/symbols/{symbol}/tick", 200, self._tick(name, bid, ask)
            case "GET", ["history", "deals" | "orders" as what]:
                return self._history(t + "/history/" + what, what, call)
            case "GET", ["requests", request_id]:
                return t + "/requests/{request}", *self._lookup(request_id)
            case "GET", ["kill-switch"]:
                return t + "/kill-switch", 200, copy.deepcopy(b.account["kill_switch"])
            case "POST", ["kill-switch"]:
                if not b.terminal_running:
                    # Engaged all the same; the sweep waits for the terminal.
                    deviation = (call.body or {}).get("deviation", 20)
                    b.account["kill_switch"] = {
                        "deviation": deviation,
                        "engaged": True,
                        "locks": [_manual_lock(1794056825000)],
                        "since": 1794056825,
                    }
                    body = _refusal("account_not_connected") | {
                        "kill_switch": copy.deepcopy(b.account["kill_switch"])
                    }
                    return t + "/kill-switch", 503, body
                return t + "/kill-switch", 200, self._engage(call)
            case "DELETE", ["kill-switch"]:
                b.account["kill_switch"] = {
                    "deviation": None,
                    "engaged": False,
                    "locks": [],
                    "since": None,
                }
                return t + "/kill-switch", 200, copy.deepcopy(b.account["kill_switch"])
            case "POST", ["orders"]:
                return t + "/orders", *self._trade(t + "/orders", call, self._place)
            case "DELETE", ["orders", ticket]:
                template = t + "/orders/{order}"
                return template, *self._trade(template, call, lambda c: self._cancel(int(ticket)))
            case "POST", ["positions", "close-all"]:
                return t + "/positions/close-all", *self._close_all(
                    t + "/positions/close-all", call
                )
            case "POST", ["positions", ticket, "close"]:
                template = t + "/positions/{position}/close"
                return template, *self._trade(template, call, lambda c: self._close(int(ticket), c))
            case _:
                self.problems.append(f"the mock doesn't answer {method} {path}")
                return None, 501, {"error": "mock_unsupported", "message": "Not in the mock."}

    # Reads.

    def _next_price(self, name: str) -> tuple[float, float]:
        prices = self.broker.prices[name]
        index = self.broker.price_index.get(name, 0)
        self.broker.price_index[name] = min(index + 1, len(prices) - 1)
        return prices[index]

    def _price(self, name: str) -> tuple[float, float]:
        prices = self.broker.prices[name]
        return prices[max(self.broker.price_index.get(name, 0) - 1, 0)]

    def _tick(self, name: str, bid: float, ask: float) -> Json:
        time_msc = self.broker.account["server_time"] * 1000
        return {
            "ask": ask,
            "bid": bid,
            "flags": 6,
            "last": 0,
            "symbol": name,
            "time_msc": time_msc,
            "volume": 0,
        }

    def _history(self, template: str, what: str, call: Call) -> tuple[str, int, Any]:
        try:
            start, end = int(call.query["from"]), int(call.query["to"])
        except (KeyError, ValueError):
            return template, 422, _refusal("invalid_request")
        if end < start:
            return template, 422, _refusal("invalid_request")
        if end - start > self.broker.longest_range:
            return template, 422, _refusal("range_too_large")
        rows = self.broker.deals if what == "deals" else self.broker.history_orders
        time_field = "time_msc" if what == "deals" else "time_done_msc"
        found = [r for r in rows if start * 1000 <= r[time_field] <= end * 1000 + 999]
        return template, 200, copy.deepcopy(found)

    def _lookup(self, request_id: str) -> tuple[int, Any]:
        request = self.broker.requests.get(request_id)
        if request is None:
            return 404, _refusal("no_such_request")
        left = self.broker.settles_after.get(request_id)
        if left is not None:
            if left <= 1:
                del self.broker.settles_after[request_id]
                self._settle(request)
            else:
                self.broker.settles_after[request_id] = left - 1
        return 200, copy.deepcopy(request)

    # Trades.

    def _trade(self, template: str, call: Call, act: Any) -> tuple[int, Any]:
        """Idempotency, the body check and the kill switch, then the trade itself."""
        key = call.key
        if key is not None and key in self.broker.keys:
            request = self.broker.requests[self.broker.keys[key]]
            return STATUS_FOR_STATE[request["state"]], copy.deepcopy(request)
        if call.method != "DELETE":
            problems = body_errors(template, call.method, call.body)
            if problems:
                return 422, _refusal("invalid_request", "; ".join(problems))
        outcome = self.broker.plan.pop(0) if self.broker.plan else "fill"
        if outcome == "lost":
            self.broker.plan.insert(0, "lost")  # every attempt, retries included
            return 503, _refusal("engine_unavailable")
        if template.endswith("/orders") and self.broker.account["kill_switch"]["engaged"]:
            return 423, _refusal("kill_switch_engaged")
        if call.body is not None and (call.body.get("magic") or 0) >= RESERVED_MAGIC:
            return 422, _refusal("magic_reserved")
        request, effects = act(call)
        if isinstance(request, int):
            return request, effects  # a refusal (status, body): nothing recorded
        # "placed+pending_forever": placed, once it settles; held until then.
        result, _, held = outcome.partition("+")
        if result in ("pending", "pending_forever"):
            result, held = "fill", result
        if result == "reject" and effects is not None:
            self._reject(request, 10018, by_broker=True)
            effects = None
        elif result == "placed" and effects is not None:
            effects = self._placed_without_deal(request)
        elif result == "partial" and effects is not None:
            self._make_partial(request, effects)
        if effects is not None:
            self._apply(effects)
        if held and request["state"] != "rejected":
            self._hold(request, effects)
            if held == "pending":
                self.broker.settles_after[request["request"]] = 2
        if key is not None:
            self.broker.keys[key] = request["request"]
        self.broker.requests[request["request"]] = request
        if outcome == "executed_then_lost":
            # Recorded and executed, but the answer never reached the client: only the same
            # key finds it.
            return 503, _refusal("engine_unavailable")
        return STATUS_FOR_STATE[request["state"]], copy.deepcopy(request)

    def _placed_without_deal(self, request: Json) -> Json:
        """MT5 took it (10008) but made no deal: an order waits on the account, no position."""
        result = request["result"]
        sent = request["sent"]
        request["state"] = "placed"
        request["message"] = "The request was placed."
        request.pop("realised", None)  # no deal: it closed nothing
        result.update(
            retcode=10008, retcode_name=RETCODES[10008], deal=0, position=0, volume=0, price=0
        )
        order = {
            "comment": sent["comment"],
            "magic": sent["magic"],
            "position": 0,
            "price_open": result["ask"] if sent["type"] == "buy" else result["bid"],
            "sl": sent["sl"],
            "symbol": sent["symbol"],
            "ticket": result["order"],
            "tp": sent["tp"],
            "type": sent["type"],
            "volume_current": sent["volume"],
            "volume_initial": sent["volume"],
        }
        return {"add_orders": [order]}

    def _make_partial(self, request: Json, effects: Json) -> None:
        """MT5 filled part of it (10010): about half, in whole volume steps."""
        symbol = self.broker.symbols[request["sent"]["symbol"]]
        step = symbol["volume_step"]
        done = round(max(step, round(request["sent"]["volume"] / 2 / step) * step), 8)
        request["state"] = "partial"
        request["message"] = "The request was partly filled."
        request["result"].update(retcode=10010, retcode_name=RETCODES[10010], volume=done)
        for deal in effects["add_deals"]:
            deal["volume"] = done
        if request["sent"]["position"]:  # a close: part of the position stays open
            position = effects["remove_positions"][0]
            rest = self._remainder(position, round(position["volume"] - done, 8))
            effects["add_positions"] = [rest]
            if self._mt4:
                request["result"]["remainder_ticket"] = rest["ticket"]
        else:
            effects["add_positions"][0]["volume"] = done

    def _new_request(self, sent: Json) -> Json:
        number = self.broker.next_request
        self.broker.next_request += 1
        return {
            "request": f"req_{number:024x}",
            "state": "completed",
            "sent": sent,
            "result": None,
            "message": "The request was completed.",
        }

    def _ticket(self) -> int:
        self.broker.next_ticket += 1
        return self.broker.next_ticket

    @property
    def _mt4(self) -> bool:
        return self.broker.account["platform"] == "mt4"

    @property
    def _ctrader(self) -> bool:
        return self.broker.account["platform"] == "ctrader"

    def _filling(self, body: Json, symbol: Json | None) -> str | tuple[int, Json] | None:
        """The filling mode a market order or a close is sent with, or the API's refusal before
        anything is recorded. A mode given is sent as it is (cTrader takes only ioc). Left out,
        cTrader sends ioc, MT4 nothing (it has no filling modes), and MT5 the symbol's: `fok` if
        it allows it, else `ioc`, else `fok` under instant or request execution and `return`
        under exchange execution. With no symbol details, or under market execution allowing
        neither fok nor ioc, MT5 refuses it (422 filling_unavailable)."""
        given = body.get("type_filling")
        if self._ctrader and given not in (None, "ioc"):
            return 422, _refusal("not_supported_on_ctrader", CTRADER_FILLING)
        if given is not None or self._mt4:
            return given
        if self._ctrader:
            return "ioc"
        if symbol is None:
            return 422, _refusal("filling_unavailable", "The symbol's details can't be read.")
        return market_filling(symbol) or (422, _refusal("filling_unavailable", NO_FILLING))

    def _sent(self, body: Json, filling: str | None) -> Json:
        """What was sent, as MqlTradeRequest, with the filling mode it went with."""
        sent = empty_sent() | body
        if filling is not None:
            sent["type_filling"] = filling
        return sent

    def _remainder(self, position: Json, volume: float) -> Json:
        """What a partial close leaves open. MT4 gives it a new ticket; its identifier stays."""
        ticket = self._ticket() if self._mt4 else position["ticket"]
        return dict(position, ticket=ticket, volume=volume)

    def _result(
        self,
        retcode: int,
        *,
        order: int = 0,
        deal: int = 0,
        volume: float = 0,
        price: float = 0,
        symbol: str = "",
    ) -> Json:
        bid, ask = self._price(symbol) if symbol in self.broker.prices else (0, 0)
        mt4: Json = {}
        if self._mt4:
            error, text = MT4_ERRORS[retcode]
            mt4 = {"mt4_error": error, "mt4_error_text": text, "remainder_ticket": 0}
        return mt4 | {
            "ask": ask,
            "bid": bid,
            "comment": "Request executed" if retcode in (10008, 10009) else "Rejected",
            "deal": deal,
            "order": order,
            "position": 0,
            "price": price,
            "retcode": retcode,
            "retcode_external": 0,
            "retcode_name": RETCODES[retcode],
            "volume": volume,
        }

    def _reject(self, request: Json, retcode: int, *, by_broker: bool = False) -> None:
        """Rejected: by the broker's trade server, or refused before it was sent (a volume off
        the symbol's step, say). A cTrader result carries cTrader's error only for the first."""
        result = self._result(retcode, symbol=request["sent"]["symbol"])
        message = "The trade server rejected the request."
        if self._mt4:
            message = f"MT4 error {result['mt4_error']}: {result['mt4_error_text']}."
        elif self._ctrader and by_broker:
            code, text = CTRADER_ERRORS[retcode]
            result |= {"ctrader_error": code, "ctrader_error_text": text, "comment": text}
            message = f"cTrader error {code}: {text}."
        request["state"] = "rejected"
        request["error"] = "trade_rejected"
        request["message"] = message
        request["result"] = result
        request.pop("realised", None)  # known to have closed nothing

    def _hold(self, request: Json, effects: Json | None) -> None:
        """No answer from the trade server yet: the trade takes effect when it settles."""
        if effects is not None:
            self._unapply(effects)
        settled = {
            k: request[k] for k in ("state", "result", "message", "realised") if k in request
        }
        self.broker.held[request["request"]] = (settled, effects)
        request["state"] = "pending"
        request["result"] = None
        request["message"] = "No answer from the trade server yet. It is not sent again."
        if "realised" in request:  # a close with no answer yet: its deals aren't known
            request["realised"] = {"status": "pending", "deals": []}

    def _settle(self, request: Json) -> None:
        settled, effects = self.broker.held.pop(request["request"])
        request.update(settled)
        if effects is not None:
            self._apply(effects)

    def _apply(self, effects: Json) -> None:
        self.broker.orders.extend(effects.get("add_orders", []))
        self.broker.positions.extend(effects.get("add_positions", []))
        self.broker.deals.extend(effects.get("add_deals", []))
        for position in effects.get("remove_positions", []):
            self.broker.positions.remove(position)
        for order in effects.get("remove_orders", []):
            self.broker.orders.remove(order)

    def _unapply(self, effects: Json) -> None:
        for order in effects.get("add_orders", []):
            self.broker.orders.remove(order)
        for position in effects.get("add_positions", []):
            self.broker.positions.remove(position)
        for deal in effects.get("add_deals", []):
            self.broker.deals.remove(deal)
        self.broker.positions.extend(effects.get("remove_positions", []))
        self.broker.orders.extend(effects.get("remove_orders", []))

    def _check_order(self, body: Json, symbol: Json, whole: float | None = None) -> int | None:
        """The retcode MT5 would reject a market order with, or None. `whole` is the volume of
        the position a close is for: closing all of it is allowed whatever the symbol's minimum.
        A filling mode the API picked from the symbol is taken as it is."""
        # MT4 has no filling modes (a symbol lists none) and ignores type_filling.
        given = body.get("type_filling")
        if not self._mt4 and given is not None and given not in symbol["filling_modes"]:
            return 10030
        closes_all = whole is not None and math.isclose(body["volume"], whole)
        if not closes_all and not _volume_ok(body["volume"], symbol):
            return 10014
        if symbol["execution"] in ("instant", "request") and not body.get("price"):
            return 10015
        if symbol["trading"] != "full":
            return 10018
        return None

    def _place(self, call: Call) -> tuple[Json, Json | None] | tuple[int, Json]:
        body: Json = call.body
        if body["type"] not in ("buy", "sell"):
            self.problems.append("the mock only fills market orders")
            return 501, _refusal("mock_unsupported")
        symbol = self.broker.symbols.get(body["symbol"])
        mt5 = not self._mt4 and not self._ctrader
        if mt5 and symbol is None and body.get("type_filling") is None:
            return 404, _refusal("no_such_symbol")
        filling = self._filling(body, symbol)
        if isinstance(filling, tuple):
            return filling
        sent = self._sent(body, filling) | {"action": "deal"}
        request = self._new_request(sent)
        retcode = 10013 if symbol is None else self._check_order(body, symbol)
        if retcode is not None:
            self._reject(request, retcode)
            return request, None
        if self.broker.account["margin_mode"] == "netting" and any(
            p["symbol"] == body["symbol"] for p in self.broker.positions
        ):
            self.problems.append("the mock doesn't net an order into an existing position")
            return 501, _refusal("mock_unsupported")
        bid, ask = self._price(body["symbol"])
        price = ask if body["type"] == "buy" else bid
        order, deal = self._ticket(), self._ticket()
        # MT5 and MT4 give a position its order's ticket; cTrader's position has its own id,
        # which the result carries in `position`.
        ticket = self._ticket() if self._ctrader else order
        time_msc = self.broker.account["server_time"] * 1000
        position = {
            "comment": body.get("comment", ""),
            "identifier": ticket,
            "magic": body.get("magic", 0),
            "price_open": price,
            "sl": body.get("sl", 0),
            "symbol": body["symbol"],
            "ticket": ticket,
            "time_msc": time_msc,
            "tp": body.get("tp", 0),
            "type": body["type"],
            "volume": body["volume"],
        }
        effects: Json = {
            "add_positions": [position],
            "add_deals": [_deal(deal, order, ticket, body, "in", price, time_msc)],
        }
        request["result"] = self._result(
            10009, order=order, deal=deal, volume=body["volume"], price=price, symbol=body["symbol"]
        )
        if self._ctrader:
            request["result"]["position"] = ticket
        return request, effects

    def _close(self, ticket: int, call: Call) -> tuple[Json, Json | None] | tuple[int, Json]:
        body: Json = call.body
        position = next((p for p in self.broker.positions if p["ticket"] == ticket), None)
        if position is None:
            return 404, _refusal("no_such_position")
        symbol = self.broker.symbols.get(position["symbol"])
        filling = self._filling(body, symbol)
        if isinstance(filling, tuple):
            return filling
        assert symbol is not None, "a test removed the symbol of a position it closes"
        side = "sell" if position["type"] == "buy" else "buy"
        sent = self._sent(body, filling)
        sent |= {"action": "deal", "symbol": position["symbol"], "type": side, "position": ticket}
        request = self._new_request(sent)
        retcode = self._check_order(body, symbol, whole=position["volume"])
        if retcode is None and body["volume"] > position["volume"] + 1e-9:
            retcode = 10014
        if retcode is not None:
            self._reject(request, retcode)
            return request, None
        bid, ask = self._price(position["symbol"])
        price = bid if position["type"] == "buy" else ask
        order, deal = self._ticket(), self._ticket()
        time_msc = self.broker.account["server_time"] * 1000
        fields = body | {"symbol": position["symbol"], "type": side}
        out = _deal(deal, order, position["identifier"], fields, "out", price, time_msc)
        effects: Json = {"add_positions": [], "add_deals": [out], "remove_positions": [position]}
        request["result"] = self._result(
            10009,
            order=order,
            deal=deal,
            volume=body["volume"],
            price=price,
            symbol=position["symbol"],
        )
        if self._ctrader:
            request["result"]["position"] = ticket
        request["realised"] = self._realised(out)
        if body["volume"] < position["volume"] - 1e-9:
            rest = self._remainder(position, round(position["volume"] - body["volume"], 8))
            effects["add_positions"].append(rest)
            if self._mt4:
                request["result"]["remainder_ticket"] = rest["ticket"]
        return request, effects

    def _realised(self, deal: Json) -> Json:
        """What a close realised, as `broker.realised` says it is known: from its closing deal."""
        if self.broker.realised != "known":
            return {"status": self.broker.realised, "deals": []}
        return {
            "status": "known",
            "profit": deal["profit"],
            "commission": deal["commission"],
            "swap": deal["swap"],
            "fee": deal["fee"],
            "currency": self.broker.account["currency"],
            "deals": [deal["ticket"]],
        }

    def _cancel(self, ticket: int) -> tuple[Json, Json | None] | tuple[int, Json]:
        order = next((o for o in self.broker.orders if o["ticket"] == ticket), None)
        if order is None:
            return 404, _refusal("no_such_order")
        sent = empty_sent() | {
            "action": "remove",
            "order": ticket,
            "symbol": order["symbol"],
            "type": order["type"],
        }
        request = self._new_request(sent)
        request["result"] = self._result(10009, order=ticket, symbol=order["symbol"])
        if self._ctrader:  # a cTrader cancel answers the order's levels as 0
            request["result"] |= {"sl": 0, "tp": 0}
        return request, {"remove_orders": [order]}

    def _engage(self, call: Call) -> Json:
        """Block new orders, then close every position and cancel every pending order."""
        deviation = (call.body or {}).get("deviation", 20)
        self.broker.account["kill_switch"] = {
            "deviation": deviation,
            "engaged": True,
            "locks": [_manual_lock(1794056825000)],
            "since": 1794056825,
        }
        closed: list[Json] = []
        for position in list(self.broker.positions):
            request = self._sweep_close(position, {"deviation": deviation})
            assert isinstance(request, dict), request
            closed.append({"position": position["ticket"], "request": request})
        cancelled: list[Json] = []
        for order in list(self.broker.orders):
            request, effects = self._cancel(order["ticket"])
            assert isinstance(request, dict) and isinstance(effects, dict)
            self._apply(effects)
            self.broker.requests[request["request"]] = request
            cancelled.append({"order": order["ticket"], "request": request})
        # Requests sent before it that could still add exposure: the switch can't sweep them yet.
        unanswered = list(self.broker.held)
        return {
            "flat": not unanswered,
            "cancelled": copy.deepcopy(cancelled),
            "closed": copy.deepcopy(closed),
            "remaining": {"positions": 0, "orders": 0},
            "unanswered": unanswered,
            "kill_switch": copy.deepcopy(self.broker.account["kill_switch"]),
            "message": "The kill switch is engaged."
            + ("" if unanswered else " The account is flat."),
        }

    # Closing all positions.

    def _close_all(self, template: str, call: Call) -> tuple[int, Any]:
        """Close every position the filters match. With `cancel_pending`, cancel every pending
        order first and close every position open after that. An Idempotency-Key's first call
        records what it read; the same key again reports the first call's requests and sends
        only what never reached the broker, never touching anything opened since."""
        body: Json = call.body or {}
        if call.body is not None:
            problems = body_errors(template, "POST", call.body)
            if problems:
                return 422, _refusal("invalid_request", "; ".join(problems))
        flatten = bool(body.get("cancel_pending"))
        filters = {name: body.get(name) for name in ("symbol", "side", "magic")}
        if flatten and any(value is not None for value in filters.values()):
            return 422, _refusal("invalid_request", "cancel_pending takes no symbol, side or magic")
        sweep = self.broker.sweeps.get(call.key or "")
        if sweep is not None and sweep["body"] != body:
            return 422, _refusal("idempotency_key_reused")
        if sweep is None:
            # Each ticket's request once one reached the broker; None until then.
            orders: dict[int, str | None] = {}
            if flatten:
                orders = {o["ticket"]: None for o in self.broker.orders}
            sweep = {"body": body, "orders": orders, "positions": None}
            if call.key is not None:
                self.broker.sweeps[call.key] = sweep

        cancellations, cancel_failed = self._sweep(sweep["orders"], self._sweep_cancel)
        if sweep["positions"] is None:  # read after the cancellations, once
            positions: dict[int, str | None] = {
                p["ticket"]: None for p in self.broker.positions if _matches(p, filters)
            }
            sweep["positions"] = positions
        closed, failed = self._sweep(
            sweep["positions"], lambda t: self._sweep_close_ticket(t, body)
        )

        open_positions = self.broker.positions
        if not flatten:
            open_positions = [p for p in open_positions if p["ticket"] in sweep["positions"]]
        # Trades with no known outcome that could still add exposure: never flat while there are.
        unanswered = list(self.broker.held)
        flat = not open_positions and not (flatten and self.broker.orders) and not unanswered
        outcome: Json = {
            "flat": flat,
            "closed": [{"position": t, "request": r} for t, r in closed],
            "failed": [refused | {"position": t} for t, refused in failed],
            "remaining": len(open_positions),
            "message": _sweep_message(flat, len(failed) + len(cancel_failed), unanswered),
        }
        if flatten:
            outcome["cancellations"] = [{"order": t, "request": r} for t, r in cancellations]
            outcome["cancel_failed"] = [refused | {"order": t} for t, refused in cancel_failed]
            outcome["orders_remaining"] = len(self.broker.orders)
        return 200, outcome

    def _sweep(
        self, tickets: dict[int, str | None], send: Any
    ) -> tuple[list[tuple[int, Json]], list[tuple[int, Json]]]:
        """Each ticket's request: recorded ones as they stand now, and a new one for each that
        nothing reached the broker for yet. Returns (sent, refused)."""
        sent: list[tuple[int, Json]] = []
        refused: list[tuple[int, Json]] = []
        for ticket, request_id in tickets.items():
            if request_id is not None:
                sent.append((ticket, copy.deepcopy(self.broker.requests[request_id])))
                continue
            answer = send(ticket)
            if "request" in answer:
                tickets[ticket] = answer["request"]
                sent.append((ticket, copy.deepcopy(answer)))
            else:
                refused.append((ticket, answer))
        return sent, refused

    def _sweep_cancel(self, ticket: int) -> Json:
        order = next((o for o in self.broker.orders if o["ticket"] == ticket), None)
        refusal = self._sweep_refusal(order, "order_not_pending")
        if refusal is not None:
            return refusal
        request, effects = self._cancel(ticket)
        assert isinstance(request, dict) and isinstance(effects, dict)
        self._apply(effects)
        self.broker.requests[request["request"]] = request
        return request

    def _sweep_close_ticket(self, ticket: int, body: Json) -> Json:
        position = next((p for p in self.broker.positions if p["ticket"] == ticket), None)
        refusal = self._sweep_refusal(position, "no_such_position")
        return refusal if refusal is not None else self._sweep_close(position, body)

    def _sweep_refusal(self, row: Json | None, gone: str) -> Json | None:
        """Why nothing reached the broker for a close or cancellation, if nothing did."""
        if row is None:
            return {"symbol": "", "error": gone, "message": "It is no longer open."}
        if self.broker.sweep_failures > 0:
            self.broker.sweep_failures -= 1
            message = "The call ran out of time before this was sent."
            return {"symbol": row["symbol"], "error": "deadline_reached", "message": message}
        return None

    def _sweep_close(self, position: Json | None, body: Json) -> Json:
        """A close-all's or the kill switch's close of a whole position. A filling mode left out
        is the symbol's, as an order without one takes it, or `return` when there is none: the
        close still goes."""
        assert position is not None
        close: Json = {"volume": position["volume"], "deviation": body.get("deviation") or 0}
        if body.get("comment"):
            close["comment"] = body["comment"]
        symbol = self.broker.symbols.get(position["symbol"])
        if body.get("type_filling"):
            close["type_filling"] = body["type_filling"]
        elif not self._mt4 and not self._ctrader:
            close["type_filling"] = (symbol and market_filling(symbol)) or "return"
        request, effects = self._close(position["ticket"], Call("POST", "", {}, {}, close))
        assert isinstance(request, dict), request
        if effects is not None:
            self._apply(effects)
        self.broker.requests[request["request"]] = request
        return request

    # The price stream.

    async def _price_stream(self, request: web.Request) -> web.StreamResponse:
        """The account's price stream, refused before it opens as the docs' Price streaming page
        says, else opened: `connected` first, then the stream's script. The stream isn't in the
        OpenAPI document, so its messages follow that page."""
        call = await self._record(request, await _json_body(request))
        # No permessage-deflate, like the gateway's WebSocket.
        socket = web.WebSocketResponse(compress=False)
        refusal = _auth_refusal(request.headers.get("Authorization")) or _stream_refusal(
            request, upgrade=socket.can_prepare(request).ok
        )
        if refusal is not None:
            call.status, call.answer = refusal
            return self._json(*refusal)
        call.status = 101
        names = request.query["symbols"].split(",") if "symbols" in request.query else []
        stream = PriceStream(names)
        with self.lock:
            self.streams.append(stream)
            script = self.broker.stream_scripts.pop(0) if self.broker.stream_scripts else []
            connected = bool(self.broker.account["connected"])
            known = [name for name in names if name in self.broker.symbols]
        await socket.prepare(request)
        first: Json = {
            "type": "connected",
            "account": ACCOUNT,
            "connected": connected,
            "max_symbols": STREAM_MAX_SYMBOLS,
            # Away from the broker, no name is confirmed or refused yet.
            "subscribed": known if connected else [],
            "pending": [] if connected else names,
            "unknown": [name for name in names if name not in known] if connected else [],
        }
        for item in [first, *script]:
            if isinstance(item, int):
                stream.close_code = item
                await socket.close(code=item)
                return socket
            await socket.send_json(item)
            stream.sent.append(item)
        async for message in socket:
            stream.received.append(message.data)
        stream.close_code = socket.close_code
        return socket

    # The TradingView hook.

    async def _hook(self, request: web.Request) -> web.Response:
        raw = await request.text()
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            message = {"_not_json": raw}
        with self.lock:
            self.hook_posts.append(message)
        return web.Response(status=200, text="")


async def _json_body(request: web.Request) -> Any:
    """The body as JSON, or its bytes when it isn't any, which no operation takes."""
    raw = await request.read()
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return raw


def _operation(method: str, path: str) -> tuple[str, dict[str, str]] | None:
    """The document's path template for a whole path with this method, and the ids in the path."""
    parts = path.split("/")
    for template, operations in OPENAPI["paths"].items():
        segments = template.split("/")
        if method.lower() not in operations or len(segments) != len(parts):
            continue
        pairs = list(zip(segments, parts, strict=True))
        if all(segment == part or segment.startswith("{") for segment, part in pairs):
            return template, {name[1:-1]: part for name, part in pairs if name.startswith("{")}
    return None


def _template_for(method: str, parts: list[str]) -> str:
    """The document's path template for a path under the account, such as /positions/7001/close."""
    for template, operations in OPENAPI["paths"].items():
        segments = template.split("/")[4:]  # after /v1/accounts/{account}
        if (
            method.lower() in operations
            and len(segments) == len(parts)
            and all(
                segment == part or segment.startswith("{")
                for segment, part in zip(segments, parts, strict=True)
            )
        ):
            return template
    raise KeyError(f"{method} {parts}")


def market_filling(symbol: Json) -> str | None:
    """The mode the API picks for an MT5 market deal that names none, or None if there is none:
    `fok` if the symbol allows it, else `ioc`, else by its execution."""
    modes = symbol["filling_modes"]
    for mode in ("fok", "ioc"):
        if mode in modes:
            return mode
    return {"instant": "fok", "request": "fok", "exchange": "return"}.get(symbol["execution"])


def _matches(position: Json, filters: Json) -> bool:
    """Whether a position matches a close-all's symbol, side and magic filters."""
    return all(
        value is None or position[name if name != "side" else "type"] == value
        for name, value in filters.items()
    )


def _sweep_message(flat: bool, unsent: int, unanswered: list[str]) -> str:
    if flat:
        return "Every matching position is closed: the account is flat."
    parts = ["Not flat."]
    if unsent:
        parts.append(
            f"{unsent} never reached the broker: send the same Idempotency-Key to retry them."
        )
    if unanswered:
        parts.append(
            f"No outcome yet for {', '.join(unanswered)}: if one fills, send the call again with a "
            "new Idempotency-Key to close what it opened."
        )
    return " ".join(parts)


def _refusal(code: str, message: str | None = None) -> Json:
    return {"error": code, "message": message or f"Refused: {code}."}


def _stream_refusal(request: web.Request, upgrade: bool) -> tuple[int, Json] | None:
    """The price stream's refusals after the key, in the gateway's order: another account, a
    request that isn't a WebSocket upgrade, then the query."""
    if request.path != PRICE_STREAM_PATH:
        return 404, _refusal("no_such_account", "No such account.")
    if not upgrade:
        return 426, _refusal("upgrade_required", "Open the stream with a WebSocket client.")
    if set(request.query) - {"symbols"}:
        return 400, _refusal("invalid_request", "The stream takes only symbols in its query.")
    names = request.query["symbols"].split(",") if "symbols" in request.query else []
    if "" in names or len(names) > STREAM_MAX_SYMBOLS:
        return 400, _refusal("invalid_request", "symbols lists 1 to 50 names, comma separated.")
    return None


def _auth_refusal(authorization: str | None) -> tuple[int, Json] | None:
    """The gateway's 401 for a call without the key or with another one, else None. It reads the
    key after exactly `Bearer `, trimmed."""
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not authorization or not authorization.startswith("Bearer ") or not given:
        message = "Send your API key as Authorization: Bearer <key>."
        return 401, _refusal("missing_api_key", message)
    if given != KEY:
        return 401, _refusal("invalid_api_key", "The API key is not valid.")
    return None


def _manual_lock(since_ms: int) -> Json:
    return {
        "source": "manual",
        "rule": None,
        "name": None,
        "template": None,
        "since_ms": since_ms,
        "auto_lift_at_ms": None,
        "flatten": True,
        "message": "The kill switch was engaged manually.",
    }


def _rule_refusal(code: str, message: str) -> Json:
    return {"error": code, "message": message}


def _ms_from_rfc3339(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def rule_account_summary() -> Json:
    """The mock's account as rules name it."""
    return {
        "id": ACCOUNT,
        "name": "ExampleBroker-Demo \u00b7 5058427372",
        "server": "ExampleBroker-Demo",
        "login": 5058427372,
        "platform": "mt5",
        "sandbox": False,
    }


def daily_loss_summary() -> Json:
    """The daily loss account rule in words, from the docs' example."""
    return {
        "scope": "Whole account",
        "trigger": "At a daily loss of 4% from the higher of day-start balance and equity",
        "actions": (
            "Close all trades, cancel pending orders and lock the account until the next reset "
            "at 17:00."
        ),
        "sentence": (
            "At a daily loss of 4% from the higher of day-start balance and equity, "
            "Close all trades, cancel pending orders and lock the account until the next reset "
            "at 17:00."
        ),
    }


def rule_summaries() -> list[Json]:
    """The mock's account rules, oldest first: an Auto breakeven position rule and a Daily loss
    limit account rule, from the docs' examples."""
    return [
        {
            "id": "rl_01kc3m9qf2v8s5t6x4b0c1d2e7",
            "name": "Auto breakeven",
            "template": "breakeven",
            "scope": "position",
            "account": rule_account_summary(),
            "definition": {
                "version": 1,
                "scope": {
                    "type": "position",
                    "symbols": ["EURUSD"],
                    "side": "all",
                    "magics": [4201],
                    "comment": None,
                    "exclude_copier_trades": True,
                    "exclude_hosted_ea_trades": False,
                    "positions": "new",
                },
                "stages": [
                    {
                        "when": {"type": "profit", "unit": "money", "value": 500},
                        "then": [
                            {"type": "breakeven", "offset": {"unit": "pips", "value": 1}},
                            {
                                "type": "trail",
                                "distance": {"unit": "pips", "value": 15},
                                "step_pips": 5,
                                "cooldown_s": 5,
                            },
                        ],
                    }
                ],
                "max_spread_pips": 3,
            },
            "summary": {
                "scope": "EURUSD",
                "trigger": "At $500 profit",
                "actions": "Move the stop 1 pip past entry. Then trail by 15 pips in steps of 5.",
                "sentence": (
                    "At $500 profit, Move the stop 1 pip past entry. "
                    "Then trail by 15 pips in steps of 5."
                ),
            },
            "enabled": True,
            "monitor_only": False,
            "version": 1,
            "status": "active",
            "applied": True,
            "lock": None,
            "suspended_until": None,
            "attention": None,
            "last_run_at": "2026-12-23T14:31:17.204Z",
            "created_at": "2026-12-23T09:15:00.000Z",
            "updated_at": "2026-12-23T09:15:00.000Z",
        },
        {
            "id": "rl_01kc3m9qf3a1b2c3d4e5f6g7h8",
            "name": "Daily loss limit",
            "template": "daily_loss",
            "scope": "account",
            "account": rule_account_summary(),
            "definition": {
                "version": 1,
                "scope": {"type": "account"},
                "stages": [
                    {
                        "when": {
                            "type": "daily_loss",
                            "unit": "percent",
                            "value": 4,
                            "basis": "higher",
                        },
                        "then": [{"type": "flatten"}, {"type": "lock"}],
                    }
                ],
                "reset": {"zone": "America/New_York", "time": "17:00", "auto_lift": True},
                "warn_at_percent": 80,
            },
            "summary": daily_loss_summary(),
            "enabled": True,
            "monitor_only": False,
            "version": 1,
            "status": "active",
            "applied": True,
            "lock": None,
            "suspended_until": None,
            "attention": None,
            "last_run_at": None,
            "created_at": "2026-12-23T09:20:00.000Z",
            "updated_at": "2026-12-23T09:20:00.000Z",
        },
    ]


def default_rule_meters() -> dict[str, list[Json]]:
    """The account rule's meters, matching the mock account's balance."""
    return {
        "rl_01kc3m9qf3a1b2c3d4e5f6g7h8": [
            {
                "kind": "daily_loss",
                "unit": "money",
                "used": 0,
                "limit": 400,
                "remaining": 400,
                "value": 0,
                "level": None,
                "day_start_balance": 10000,
                "day_start_equity": 10000,
                "estimated": False,
            }
        ]
    }


def copier_account(
    account: str, login: int, server: str, platform: str, region: str = "london"
) -> Json:
    """An account as a copier shows it: its broker login and the host it runs on."""
    return {
        "id": account,
        "login": login,
        "server": server,
        "platform": platform,
        "region": region,
        "location": {"london": "London", "new-york": "New York"}[region],
        "host_kind": "shared",
        "sandbox": False,
    }


def copier_summaries() -> list[Json]:
    """The workspace's copiers as GET /v1/copiers lists them, from the docs' example: the mock's
    account as a Master copying to an MT4 and a cTrader Follower (one of them switched off), and
    one that has copied nothing yet."""
    return [
        {
            "id": "cp_01kc3m9qf2v8s5t6x4b0c1d2e7",
            "name": "Prop 100k to 200k",
            "status": "active",
            "kill_switch": False,
            "kill_switch_at": None,
            "revision": 4,
            "applied": True,
            "master": copier_account(ACCOUNT, 5058427372, "ExampleBroker-Demo", "mt5"),
            "followers": [
                {
                    "id": "cf_01kc3m9qf3a1b2c3d4e5f6g7h8",
                    "account": copier_account(
                        "acc_0195f1e2a3b47c8d9e0f1a2b3c4d7a10", 7130211, "Pepperstone-Edge04", "mt4"
                    ),
                    "enabled": True,
                },
                {
                    "id": "cf_01kc3m9qf4b2c3d4e5f6g7h8j9",
                    "account": copier_account(
                        "acc_0195f1e2a3b47c8d9e0f1a2b3c4d8b21",
                        3402117,
                        "IC Markets-Demo",
                        "ctrader",
                        region="new-york",
                    ),
                    "enabled": False,
                },
            ],
            "symbols": {"to_check": 0, "unmapped": 1, "confirmed": 9},
            "last_24h": {"copied": 14, "skipped": 2, "failed": 0, "last_copy_ms": 1794067512304},
            "created_at": 1793894739212,
        },
        {
            "id": "cp_01kc3n2b7x4d9e0f1g2h3j4k5m",
            "name": "MT4 to MT5",
            "status": "active",
            "kill_switch": False,
            "kill_switch_at": None,
            "revision": 1,
            "applied": True,
            "master": copier_account(
                "acc_0195f1e2a3b47c8d9e0f1a2b3c4d9c32", 2100458113, "ExampleBroker-Live", "mt4"
            ),
            "followers": [
                {
                    "id": "cf_01kc3n2b7y5e0f1g2h3j4k5m6n",
                    "account": copier_account(
                        "acc_0195f1e2a3b47c8d9e0f1a2b3c4dad43",
                        5058431190,
                        "ExampleBroker-Demo",
                        "mt5",
                        region="new-york",
                    ),
                    "enabled": True,
                }
            ],
            "symbols": {"to_check": 0, "unmapped": 0, "confirmed": 24},
            "last_24h": {"copied": 0, "skipped": 0, "failed": 0, "last_copy_ms": None},
            "created_at": 1793967900120,
        },
    ]


def webhook_list() -> list[Json]:
    """The workspace's webhooks as GET /v1/webhooks lists them (oldest first), from the docs'
    example: one for every account, healthy, and one for the mock's account that Brokersocket
    auto-paused after 24 failed deliveries in a row."""
    return [
        {
            "id": "wh_01j7k3m9qf2v8s5t6x4b0c1d2e",
            "name": "Trade journal sync",
            "url": "https://example.com/hooks/brokersocket",
            "events": ["account.disconnected", "alert.refused", "trading.*"],
            "matches": [
                "deal.created",
                "request.settled",
                "order.closed",
                "account.disconnected",
                "alert.refused",
            ],
            "accounts": None,
            "status": "active",
            "paused_at": None,
            "secret_hint": "k2Pw",
            "rotation": None,
            "health": {
                "consecutive_failures": 0,
                "failing_since": None,
                "last_failure_status": None,
                "last_failure_error": None,
            },
            "stats": {
                "last_delivery_at": 1794067134081,
                "delivered_24h": 148,
                "failed_24h": 0,
                "deliveries_30d": 1932,
            },
            "created_by": None,
            "created_via": "api",
            "created_at": 1792510021507,
            "updated_at": 1792510021507,
        },
        {
            "id": "wh_01j8m2n4p6q8r0s2t4v6w8x0y2",
            "name": "Ops alerts",
            "url": "https://ops.example.com/brokersocket",
            "events": ["account_health.*"],
            "matches": [
                "account.disconnected",
                "account.reconnected",
                "account.status",
                "kill_switch.engaged",
                "kill_switch.lifted",
                "billing_hold.on",
                "billing_hold.off",
            ],
            "accounts": [ACCOUNT],
            "status": "auto_paused",
            "paused_at": 1794041215400,
            "secret_hint": "Q7vd",
            "rotation": None,
            "health": {
                "consecutive_failures": 24,  # auto-paused after 24 in a row
                "failing_since": 1794020815400,
                "last_failure_status": 502,
                "last_failure_error": None,
            },
            "stats": {
                "last_delivery_at": 1794041215400,
                "delivered_24h": 0,
                "failed_24h": 24,
                "deliveries_30d": 41,
            },
            "created_by": "Sam Lee",
            "created_via": "dashboard",
            "created_at": 1792768800114,
            "updated_at": 1794041215400,
        },
    ]


def _volume_ok(volume: float, symbol: Json) -> bool:
    if volume < symbol["volume_min"] - 1e-9 or volume > symbol["volume_max"] + 1e-9:
        return False
    steps = (volume - symbol["volume_min"]) / symbol["volume_step"]
    return math.isclose(steps, round(steps), abs_tol=1e-6)


def _deal(
    ticket: int, order: int, position: int, body: Json, entry: str, price: float, time_msc: int
) -> Json:
    return {
        "comment": body.get("comment", ""),
        "commission": -0.07,
        "entry": entry,
        "fee": 0,
        "magic": body.get("magic", 0),
        "order": order,
        "position": position,
        "price": price,
        "profit": 0 if entry == "in" else 0.12,
        "reason": "expert",
        "swap": 0,
        "symbol": body["symbol"],
        "ticket": ticket,
        "time_msc": time_msc,
        "type": body["type"],
        "volume": body["volume"],
    }
