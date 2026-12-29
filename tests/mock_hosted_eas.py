"""The mock's Hosted EAs: the accounts, builds, charts, logs and data files the /v1/ea calls answer
from, and the compile, upload and download services the SDKs' helpers call.

The services aren't the API: each is called with the grant made for it, or for a download with
nothing, and never with the API key. They aren't in the OpenAPI document either, so their answers
are checked against the schemas here, written from the docs' Hosted EAs page and the SDKs' types.
`mock_brokersocket` routes the calls here, and keeps the problems the services report."""

from __future__ import annotations

import copy
import hashlib
import pathlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from aiohttp import BodyPartReader, web
from jsonschema import Draft202012Validator

if TYPE_CHECKING:
    from mock_brokersocket import Broker

Json = dict[str, Any]
Answer = tuple[int, Any]

# Where the mock serves the services, on its own address. Nothing of the API's is under here.
SERVICES_PATH = "/mock-services"
COMPILE_PATH = f"{SERVICES_PATH}/compile"
DOWNLOAD_PATH = f"{SERVICES_PATH}/download/"  # then the program's token
UPLOADS_PATH = f"{SERVICES_PATH}/uploads"  # the `url` of the upload grants
UPLOAD_FILE_PATH = f"{UPLOADS_PATH}/v1/files"

# What the default account hosts, and the account that could host its first EA.
EA_FILE = "3f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f"
EA_CHART = "7a8b9c0d-1e2f-4a3b-8c9d-0e1f2a3b4c5d"
EA_SHA256 = "a3f1c2d4e5b60718293a4b5c6d7e8f90112233445566778899aabbccddeeff00"
EA_PREVIOUS_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ELIGIBLE_ACCOUNT = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e70"
DATA_FILE = "state/levels.csv"
LAUNCH_STARTED_MS = 1798279200000  # 2026-12-26T10:00:00Z
DEPLOYED_AT = "2026-12-26T10:00:00Z"
# What a compile makes: every byte value, so a program that was decoded as text shows up as changed.
COMPILED_PROGRAM = b"EX5 mock program\x00" + bytes(range(256)) * 4


@dataclass
class EaServices:
    """What the grants and links given out so far are for."""

    # Each compile grant, with the platform and entry file asked for and the mock's address.
    compile_grants: dict[str, Json] = field(default_factory=dict[str, Json])
    # Each upload grant, with its upload, account and declared file, and the `content` that arrived.
    upload_grants: dict[str, Json] = field(default_factory=dict[str, Json])
    programs: dict[str, bytes] = field(default_factory=dict[str, bytes])  # by download token


# The fixtures.


def hosted_accounts(account: str) -> list[Json]:
    """The accounts that host EAs, as GET /v1/ea/accounts/{account} answers them: the mock account,
    running Grid on one EURUSD chart that may not trade."""
    return [
        {
            **_no_eas(account, 5058427372),
            "launch_started_ms": LAUNCH_STARTED_MS,
            "uptime_seconds": 3600,
            "files": [
                {
                    "id": EA_FILE,
                    "name": "Grid.ex5",
                    "sha256": EA_SHA256,
                    "charts": [
                        {
                            "id": EA_CHART,
                            "symbol": "EURUSD",
                            "timeframe": "H1",
                            "preset": None,
                            "inputs": {"Lots": "0.10", "MagicNumber": "1001"},
                            "paused": False,
                            "allow_trading": False,
                            "input_count": 2,
                            "report": _running(),
                        }
                    ],
                    "urls": [],
                    "size": 4096,
                    "deployed_at": DEPLOYED_AT,
                    "history": [
                        {
                            "name": "Grid.ex5",
                            "sha256": EA_PREVIOUS_SHA256,
                            "size": 4096,
                            "deployed_at": "2026-12-20T10:00:00Z",
                            "replaced_at": DEPLOYED_AT,
                        }
                    ],
                }
            ],
        }
    ]


def _no_eas(account: str, login: int) -> Json:
    return {
        "id": account,
        "login": login,
        "server": "ExampleBroker-Demo",
        "platform": "mt5",
        "status": "enabled",
        "ea_trial": None,
        "payment_due": None,
        "resumable": False,
        "startup": None,
        "launch_started_ms": None,
        "auto_trading": True,
        "uptime_seconds": None,
        "reconnecting": False,
        "runner_unavailable": False,
        "files": [],
        "indicators": [],
    }


def _running() -> Json:
    return {"state": "running", "failure": None, "last_event": None}


def eligible_accounts() -> list[Json]:
    return [
        {
            "id": ELIGIBLE_ACCOUNT,
            "login": 5058427390,
            "server": "ExampleBroker-Demo",
            "platform": "mt5",
            "region": "london",
            "trial": True,
            "can_attach_now": True,
        }
    ]


def ea_logs() -> dict[str, list[Json]]:
    """The terminal's logs by kind, oldest first: a line from the run before, then this run's."""
    at = LAUNCH_STARTED_MS
    return {
        "experts": [
            _line(at - 3_600_000, "Grid (EURUSD,H1) error 4756"),
            _line(at + 1_000, "expert Grid (EURUSD,H1) loaded successfully"),
            _line(at + 2_000, "Grid (EURUSD,H1) levels loaded: 12"),
            _line(at + 3_000, "Grid (EURUSD,H1) order failed: trading is not allowed (4752)"),
        ],
        "journal": [
            _line(at + 500, "'5058427372': authorized on ExampleBroker-Demo"),
        ],
    }


def _line(at_ms: int, text: str) -> Json:
    at = datetime.fromtimestamp(at_ms / 1000, timezone.utc)
    return {"at_ms": at_ms, "raw": f"{at:%Y.%m.%d %H:%M:%S}.{at_ms % 1000:03} {text}"}


def ea_data_files(account: str) -> dict[str, dict[str, bytes]]:
    """Each hosted account's files in `MQL5/Files`, by path."""
    return {account: {DATA_FILE: b"level,price\n1,1.0841\n"}}


# The API's calls.


def hosted_ea_answer(
    broker: Broker,
    base_url: str,
    operation: str,
    path: dict[str, str],
    query: dict[str, str],
    body: Any,
) -> Answer | None:
    """The answer to a Hosted EA operation, by its id in the OpenAPI document, or None for one the
    mock doesn't know. The query and body are already checked against the document."""
    if operation == "create_ea_compile_url":
        return _compile_url(broker, base_url, body)
    if operation == "list_hosted_eas":
        return 200, {
            "accounts": [_account_row(broker, account) for account in broker.hosted_accounts],
            "eligible": copy.deepcopy(broker.eligible_accounts),
        }

    account = next((a for a in broker.hosted_accounts if a["id"] == path["account"]), None)
    eligible = next((a for a in broker.eligible_accounts if a["id"] == path["account"]), None)
    if account is None:
        takes_first_upload = operation in ("create_ea_upload_url", "attach_hosted_ea")
        if not takes_first_upload or eligible is None or not eligible["can_attach_now"]:
            return 404, _refusal("not_found", "This account doesn't host EAs.")
    elif broker.eas_unpaid and _needs_payment(operation, account, path, body):
        return 402, _refusal(
            "payment_required",
            "EA hosting for this account is stopped until its payment is made. Update the card on "
            "the billing page.",
        )
    if operation == "create_ea_upload_url":
        return _upload_grants(broker, base_url, path["account"], body)
    if operation == "attach_hosted_ea" and account is None:
        assert eligible is not None
        account = {
            **_no_eas(eligible["id"], eligible["login"]),
            "launch_started_ms": LAUNCH_STARTED_MS,
            **{name: eligible[name] for name in ("server", "platform")},
        }
        answer = _attach(broker, account, body)
        if answer[0] == 200:  # the first EA makes it a hosted account
            broker.eligible_accounts.remove(eligible)
            broker.hosted_accounts.append(account)
        return answer
    assert account is not None

    if operation == "get_hosted_ea":
        return 200, _shown(broker, account)
    if operation == "get_hosted_ea_logs":
        return 200, _log_tail(broker, account, path["kind"], query)
    if operation == "attach_hosted_ea":
        return _attach(broker, account, body)
    if operation == "update_hosted_ea_auto_trading":
        account["auto_trading"] = body["enabled"]
        return _changed(broker, account)
    if operation == "control_hosted_ea":
        return _control(broker, account, body["action"])
    if "data_file" in operation:
        return _data_files(broker, account, operation, query, body)
    if "chart" in path:
        return _chart_change(broker, account, operation, path["chart"], body)
    if "file" in path:
        return _file_change(broker, account, operation, path["file"], body)
    return None


def _refusal(error: str, message: str) -> Json:
    refusal: Json = {"error": error, "message": message}
    return {**refusal, "errors": {}} if error == "invalid" else refusal


NO_SUCH_EA = 404, _refusal("not_found", "That EA or chart isn't on this account any more.")


def _needs_payment(operation: str, account: Json, path: dict[str, str], body: Any) -> bool:
    """Whether a change can start an EA or brings files. Reads, deletes and stopping need none."""
    if operation == "control_hosted_ea":
        return body["action"] != "pause"
    if operation == "update_hosted_ea_auto_trading":
        return body["enabled"]
    if operation == "update_hosted_ea_chart":
        charts = [chart for file in account["files"] for chart in file["charts"]]
        chart = next((chart for chart in charts if chart["id"] == path["chart"]), {"paused": False})
        return not body.get("paused", chart["paused"]) or body.get("allow_trading", False)
    return operation in (
        "create_ea_upload_url",
        "attach_hosted_ea",
        "replace_hosted_ea",
        "rollback_hosted_ea",
        "update_hosted_ea_urls",
        "attach_hosted_ea_chart",
        "commit_hosted_ea_data_file",
    )


def _shown(broker: Broker, account: Json) -> Json:
    """The account in full. While it isn't paid for its EAs are held, so no chart runs."""
    shown = copy.deepcopy(account)
    if broker.eas_unpaid:
        shown.update(status="billing_hold", payment_due={"cents": 300, "attempted": True})
        for file in shown["files"]:
            for chart in file["charts"]:
                chart["report"] = None
    return shown


def _account_row(broker: Broker, account: Json) -> Json:
    """The account as the list shows it."""
    shown = _shown(broker, account)
    charts = [chart for file in shown["files"] for chart in file["charts"]]
    states = [chart["report"]["state"] for chart in charts if chart["report"] is not None]
    kept = ("id", "login", "server", "platform", "ea_trial", "payment_due", "status")
    switches = ("auto_trading", "runner_unavailable", "reconnecting")
    return {
        **{name: shown[name] for name in (*kept, *switches)},
        "region": "london",
        "trial": False,
        "startup_state": shown["startup"] and shown["startup"]["kind"],
        "chart_count": len(charts),
        "active_charts": states.count("running"),
        "failed_charts": states.count("failed"),
    }


def _log_tail(broker: Broker, account: Json, kind: str, query: dict[str, str]) -> Json:
    started = account["launch_started_ms"]
    lines = broker.ea_logs[kind]
    if "since_ms" in query:
        lines = [line for line in lines if line["at_ms"] >= int(query["since_ms"])]
    if query.get("current_run") == "true":
        lines = [line for line in lines if started is not None and line["at_ms"] >= started]
    if "chart" in query:
        charts = [chart for file in account["files"] for chart in file["charts"]]
        named = [f"({c['symbol']},{c['timeframe']})" for c in charts if c["id"] == query["chart"]]
        lines = [line for line in lines if any(name in line["raw"] for name in named)]
    if query.get("problems_only") == "true":
        lines = [line for line in lines if "error" in line["raw"] or "failed" in line["raw"]]
    newest = lines[-int(query.get("limit", 100)) :]
    return {"kind": kind, "launch_started_ms": started, "lines": copy.deepcopy(newest)}


def _changed(broker: Broker, account: Json, **answer: Any) -> Answer:
    """A change that worked. The terminal starts again with it, unless the EAs are stopped."""
    if account["status"] != "enabled":
        return 200, {"ok": True, "launch_started_ms": None, **answer}
    account["launch_started_ms"] = started = account["launch_started_ms"] + 60_000
    for file in account["files"]:
        for chart in file["charts"]:
            chart["report"] = None if chart["paused"] else _running()
            if not chart["paused"]:
                name = pathlib.PurePath(file["name"]).stem
                on = f"({chart['symbol']},{chart['timeframe']})"
                loaded = _line(started + 1_000, f"expert {name} {on} loaded successfully")
                broker.ea_logs["experts"].append(loaded)
    return 200, {"ok": True, "launch_started_ms": started, **answer}


def _control(broker: Broker, account: Json, action: str) -> Answer:
    if action == "pause":
        account["status"] = "paused"
        for file in account["files"]:
            for chart in file["charts"]:
                chart["report"] = None
        return 200, {"ok": True}
    if action == "resume" and account["status"] == "enabled":
        return 200, {"ok": True}
    if action == "restart" and account["status"] != "enabled":
        return 409, _refusal("conflict", "These EAs are stopped. Resume them first.")
    account["status"] = "enabled"
    return _changed(broker, account)


def _uploaded(broker: Broker, account: str, upload: str, ref: Json, kind: str) -> bytes | None:
    """The content of a file that arrived in this upload for the account, or None."""
    wanted = {
        "account": account,
        "upload": upload,
        "kind": kind,
        **{name: ref[name] for name in ("name", "size", "sha256")},
    }
    for file in broker.ea_services.upload_grants.values():
        if wanted.items() <= file.items():
            return file["content"]
    return None


def _not_uploaded(
    broker: Broker, account: str, upload: str, refs: list[Json], kind: str
) -> Answer | None:
    """The refusal of files that this upload doesn't hold for the account, else None."""
    for ref in refs:
        if _uploaded(broker, account, upload, ref, kind) is None:
            message = f"{ref['name']} is not the file that was uploaded. Upload it again."
            return 422, _refusal("invalid", message)
    return None


def _attach(broker: Broker, account: Json, body: Json) -> Answer:
    file, indicators = body["file"], body.get("indicators", [])
    upload = body["upload"]
    if any(held["name"] == file["name"] for held in account["files"]):
        return 409, _refusal("conflict", f"An EA named {file['name']} is already uploaded.")
    refusal = _not_uploaded(broker, account["id"], upload, [file], "expert") or _not_uploaded(
        broker, account["id"], upload, indicators, "indicator"
    )
    file_id = str(uuid.uuid4())
    if refusal or (refusal := _add_indicators(account, file_id, indicators)):
        return refusal
    account["files"].append(
        {
            "id": file_id,
            **file,
            "charts": [_chart(chart) for chart in body.get("charts", [])],
            "urls": body.get("urls", []),
            "deployed_at": DEPLOYED_AT,
            "history": [],
        }
    )
    return _changed(broker, account, file_id=file_id)


def _add_indicators(account: Json, file_id: str, refs: list[Json]) -> Answer | None:
    """Add an EA's indicators, or put new builds in place of its own. One that another EA uses can't
    be changed to another build."""
    held = {indicator["name"]: indicator for indicator in account["indicators"]}
    for ref in refs:
        known = held.get(ref["name"])
        if known and known["sha256"] != ref["sha256"] and set(known["experts"]) - {file_id}:
            message = f"This account already has a different build of {ref['name']}."
            return 409, _refusal("conflict", message)
    for ref in refs:
        experts = held.get(ref["name"], {"experts": []})["experts"]
        held[ref["name"]] = {
            "name": ref["name"],
            "sha256": ref["sha256"],
            "experts": [*(expert for expert in experts if expert != file_id), file_id],
        }
    account["indicators"] = list(held.values())
    return None


def _chart(given: Json) -> Json:
    """A new chart, which can't trade unless it says so."""
    chart: Json = {
        "id": str(uuid.uuid4()),
        "preset": None,
        "inputs": {},
        "paused": False,
        "allow_trading": False,
        **given,
    }
    return {**chart, "input_count": len(chart["inputs"]), "report": None}


def _file_change(broker: Broker, account: Json, operation: str, file_id: str, body: Any) -> Answer:
    file = next((file for file in account["files"] if file["id"] == file_id), None)
    if file is None:
        return NO_SUCH_EA
    if operation == "attach_hosted_ea_chart":
        file["charts"].append(_chart(body))
    elif operation == "update_hosted_ea_urls":
        if file["urls"] == body["urls"]:
            return 200, {"ok": True, "launch_started_ms": None}
        file["urls"] = body["urls"]
    elif operation == "delete_hosted_ea":
        account["files"].remove(file)
        for indicator in account["indicators"]:
            indicator["experts"] = [e for e in indicator["experts"] if e != file_id]
        account["indicators"] = [i for i in account["indicators"] if i["experts"]]
    elif operation == "replace_hosted_ea":
        indicators, upload = body.get("indicators", []), body["upload"]
        refusal = (
            _not_uploaded(broker, account["id"], upload, [body["file"]], "expert")
            or _not_uploaded(broker, account["id"], upload, indicators, "indicator")
            or _add_indicators(account, file_id, indicators)
        )
        if refusal:
            return refusal
        _put_build(file, body["file"])
        file["urls"] = body.get("urls", file["urls"])
    else:  # rollback_hosted_ea
        wanted = (body or {}).get("sha256")
        builds = [b for b in file["history"] if wanted is None or b["sha256"] == wanted]
        if not builds:
            return 404, _refusal("not_found", "That build isn't in this EA's history.")
        file["history"].remove(builds[0])
        _put_build(file, builds[0])
    return _changed(broker, account)


def _put_build(file: Json, build: Json) -> None:
    """Make a build the EA's active one. The one it replaces goes into the history."""
    outgoing = {name: file[name] for name in ("name", "sha256", "size", "deployed_at")}
    file["history"].insert(0, {**outgoing, "replaced_at": DEPLOYED_AT})
    file.update({name: build[name] for name in ("name", "sha256", "size")})


def _chart_change(
    broker: Broker, account: Json, operation: str, chart_id: str, body: Any
) -> Answer:
    for file in account["files"]:
        for chart in file["charts"]:
            if chart["id"] != chart_id:
                continue
            if operation == "delete_hosted_ea_chart":
                file["charts"].remove(chart)
                return _changed(broker, account)
            change = dict(body)
            kept = {} if change.pop("replace_inputs", False) else chart["inputs"]
            if "inputs" in change:
                change["inputs"] = {**kept, **change["inputs"]}
            chart.update(change)
            chart["input_count"] = len(chart["inputs"])
            return _changed(broker, account)
    return NO_SUCH_EA


def _data_files(
    broker: Broker, account: Json, operation: str, query: dict[str, str], body: Any
) -> Answer:
    files = broker.ea_data_files.setdefault(account["id"], {})
    if operation == "list_hosted_ea_data_files":
        listed = [
            {"path": path, "size": len(content), "modified_at": DEPLOYED_AT}
            for path, content in sorted(files.items())
        ]
        return 200, {"files": listed, "truncated": False}
    if operation == "commit_hosted_ea_data_file":
        ref, upload = body["file"], body["upload"]
        content = _uploaded(broker, account["id"], upload, ref, "data_file")
        if content is None:
            message = f"{ref['name']} is not the file that was uploaded. Upload it again."
            return 422, _refusal("invalid", message)
        files[ref["path"]] = content
        return 200, {"ok": True}
    if query["path"] not in files:
        return 404, _refusal("not_found", "There is no such file.")
    if operation == "delete_hosted_ea_data_file":
        del files[query["path"]]
        return 200, {"ok": True}
    return 200, files[query["path"]]


# The grants, and the services they are for.


def _expires(minutes: int) -> str:
    return f"{datetime.now(timezone.utc) + timedelta(minutes=minutes):%Y-%m-%dT%H:%M:%SZ}"


def _compile_url(broker: Broker, base_url: str, body: Json) -> Answer:
    asked = {"platform": body["platform"], "entry_file": body.get("entry_file")}
    if asked["entry_file"] and not asked["entry_file"].endswith(_source_type(asked["platform"])):
        message = f"entry_file must end in {_source_type(asked['platform'])}."
        errors = {"entry_file": [message]}
        return 422, {"error": "invalid", "message": message, "errors": errors}
    grant = f"mock-compile-grant-{uuid.uuid4().hex}"
    broker.ea_services.compile_grants[grant] = {**asked, "base_url": base_url}
    url = base_url + COMPILE_PATH
    return 200, {"compile_url": url, "grant": grant, **asked, "expires_at": _expires(15)}


def _source_type(platform: str) -> str:
    return ".mq5" if platform == "mt5" else ".mq4"


def _upload_grants(broker: Broker, base_url: str, account: str, body: Json) -> Answer:
    files, upload = body["files"], str(uuid.uuid4())
    if not files:
        return 422, _refusal("invalid", "Name at least one file.")
    if len(files) > 1 and any(file["kind"] == "data_file" for file in files):
        message = "Upload a data file on its own, without EAs or indicators."
        return 422, _refusal("invalid", message)
    granted: list[Json] = []
    for file in files:
        grant = f"mock-upload-grant-{uuid.uuid4().hex}"
        kept = {**file, "account": account, "upload": upload, "content": None}
        broker.ea_services.upload_grants[grant] = kept
        granted.append({"name": file["name"], "grant": grant})
    url = base_url + UPLOADS_PATH
    return 200, {"upload": upload, "url": url, "expires_at": _expires(30), "files": granted}


async def service_body(request: web.Request) -> Any:
    """What a service call sent, as `calls` keeps it: a compile's `{"sources": [{"name",
    "content"}], "entry_file"}`, a file's bytes, or None for a download."""
    if not request.content_type.startswith("multipart/"):
        return await request.read() or None
    form: Json = {"sources": [], "entry_file": None}
    reader = await request.multipart()
    while (part := await reader.next()) is not None:
        assert isinstance(part, BodyPartReader), "a part of the form is itself multipart"
        content = bytes(await part.read())
        if part.name == "source":
            form["sources"].append({"name": part.filename, "content": content})
        else:
            form[part.name or ""] = content.decode()
    return form


def service_answer(
    broker: Broker, method: str, path: str, authorization: str | None, body: Any
) -> tuple[int, Any, list[str]]:
    """A service's answer (a download's is bytes), and what was wrong with the call."""
    if (method, path) == ("POST", COMPILE_PATH):
        status, answer, problems = _compile(broker, authorization, body)
        schema = COMPILED if status == 200 and answer["status"] == "compiled" else COMPILE_FAILED
    elif (method, path) == ("PUT", UPLOAD_FILE_PATH):
        status, answer, problems = _put_file(broker, authorization, body)
        schema = SCAN
    elif method == "GET" and path.startswith(DOWNLOAD_PATH):
        # The real service doesn't read a credential here, so only the mock says one was sent.
        sent = [] if authorization is None else ["a download carries no Authorization header"]
        program = broker.ea_services.programs.get(path.removeprefix(DOWNLOAD_PATH))
        if program is not None:
            return 200, program, sent
        message = "This download has expired. Compile the source again."
        return 404, _refusal("not_found", message), sent
    else:
        return 404, _refusal("not_found", "Not found."), ["no service answers this"]
    schema = schema if status == 200 else REFUSAL
    errors = Draft202012Validator(schema).iter_errors(answer)
    return status, answer, [*problems, *(error.message for error in errors)]


def _granted(grants: dict[str, Json], authorization: str | None) -> Json | None:
    scheme, _, grant = (authorization or "").partition(" ")
    return grants.get(grant) if scheme == "Bearer" else None


def _compile(broker: Broker, authorization: str | None, form: Any) -> tuple[int, Any, list[str]]:
    """The compile service: every source compiles to `broker.compiled_program`, except while
    `broker.compile_failures` are left. Which source is the program follows the service's rules."""
    grant = _granted(broker.ea_services.compile_grants, authorization)
    if grant is None:
        message = "This compile isn't authorized. Ask for a new compile URL and try again."
        return 401, _refusal("invalid_grant", message), ["a compile without its own grant"]
    if not isinstance(form, dict) or not form["sources"]:
        message = "Send the source as multipart/form-data, with at least one source part."
        return 400, _refusal("bad_request", message), ["a compile without a source part"]
    unknown = [name for name in form if name not in ("sources", "entry_file")]
    problems = [f"a compile takes no {name} part" for name in unknown]
    names = [source["name"] for source in form["sources"]]
    if any(name.endswith(".zip") for name in names):
        problems.append("the mock doesn't open a .zip: send its files as source parts")

    source_type = _source_type(grant["platform"])
    entries = [name for name in names if name.endswith(source_type)]
    entry = form["entry_file"] or grant["entry_file"]
    if not entries:
        return 422, _refusal("bad_source", f"There is no {source_type} file."), problems
    if entry is None and len(entries) > 1:
        refusal = _refusal("entry_required", "Name the entry_file: there are several programs.")
        return 422, {**refusal, "entries": entries}, problems
    if entry is not None and entry not in entries:
        refusal = _refusal("entry_not_found", f"{entry} isn't in the upload.")
        return 422, {**refusal, "entries": entries}, problems
    entry = entry or entries[0]

    failed = broker.compile_failures > 0
    warning = _diagnostic(entry, "warning", 43, "possible loss of data due to type conversion")
    answer: Json = {
        "status": "failed" if failed else "compiled",
        "entry_file": entry,
        "errors": 1 if failed else 0,
        "warnings": 1,
        "diagnostics": [warning],
        "compile_ms": 1400,
        "analysis": source_analysis(),
    }
    if failed:
        broker.compile_failures -= 1
        error = _diagnostic(entry, "error", 256, "undeclared identifier 'LotSize'")
        answer["diagnostics"] = [error, warning]
        return 200, answer, problems
    token, program = uuid.uuid4().hex, broker.compiled_program
    broker.ea_services.programs[token] = program
    answer.update(
        file=pathlib.PurePosixPath(entry).stem + source_type.replace("mq", "ex"),
        dll_import=False,
        size=len(program),
        sha256=hashlib.sha256(program).hexdigest(),
        # The service's own address, as the grant's compile_url named it.
        download_url=grant["base_url"] + DOWNLOAD_PATH + token,
        expires_at=_expires(15),
    )
    answer.update(copy.deepcopy(broker.compiled_changes))
    return 200, answer, problems


def _diagnostic(file: str, severity: str, code: int, message: str) -> Json:
    line = 42 if severity == "error" else 67
    return {
        "file": file,
        "line": line,
        "column": 5,
        "severity": severity,
        "code": code,
        "message": message,
    }


def source_analysis() -> Json:
    """What the compile service reads in the source. The mock answers it for any source."""
    return {
        "inputs": [
            {
                "name": "InpLots",
                "mql_type": "double",
                "default": "0.10",
                "label": "Order lot size",
                "group": "Risk",
                "options": None,
            },
            {
                "name": "InpMode",
                "mql_type": "ENUM_ENTRY_MODE",
                "default": "MODE_BREAKOUT",
                "label": "Entry mode",
                "group": "Strategy",
                "options": [
                    {"value": "0", "name": "MODE_BREAKOUT", "label": "Breakout"},
                    {"value": "1", "name": "MODE_PULLBACK", "label": None},
                ],
            },
        ],
        "web_requests": [],
        "has_dynamic_web_request": False,
        "custom_indicators": [],
        "has_magic_input": False,
        "preflight_warnings": [
            {
                "code": "missing_magic_input",
                "message": "No input has magic in its name, so its trades can't be told apart.",
            }
        ],
    }


def _put_file(broker: Broker, authorization: str | None, body: Any) -> tuple[int, Any, list[str]]:
    """The upload service: a file is stored when it is the one its grant was made for."""
    grants = broker.ea_services.upload_grants
    declared = _granted(grants, authorization)
    if declared is None:
        message = "This upload isn't authorized. Start it again."
        return 401, _refusal("invalid_grant", message), ["an upload without its own grant"]
    content = body if isinstance(body, bytes) else b""
    sent = {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    if sent.items() <= declared.items():
        declared["content"] = content
        return 200, {"status": "clean", "sha256": sent["sha256"]}, []
    # Another file of these grants, or one that isn't what was declared.
    others = [file["name"] for file in grants.values() if sent.items() <= file.items()]
    problem = (
        f"the grant for {declared['name']} was used to send {others[0]}"
        if others
        else f"{declared['name']} isn't the size and SHA-256 declared: {sent}"
    )
    message = "The file didn't arrive as it was sent. Try again."
    return 422, _refusal("file_mismatch", message), [problem]


# The services' answers, field by field as the SDKs type them.


def _object(properties: Json, optional: tuple[str, ...] = ()) -> Json:
    return {
        "type": "object",
        "properties": properties,
        "required": [name for name in properties if name not in optional],
        "additionalProperties": False,
    }


def _list(items: Json) -> Json:
    return {"type": "array", "items": items}


_TEXT: Json = {"type": "string"}
_TEXT_OR_NULL: Json = {"type": ["string", "null"]}
_COUNT: Json = {"type": "integer", "minimum": 0}
_COUNT_OR_NULL: Json = {"type": ["integer", "null"]}
_SWITCH: Json = {"type": "boolean"}
_SHA256: Json = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_DIAGNOSTIC = _object(
    {
        "file": _TEXT,
        "line": _COUNT_OR_NULL,
        "column": _COUNT_OR_NULL,
        "severity": {"enum": ["error", "warning"]},
        "code": _COUNT_OR_NULL,
        "message": _TEXT,
    }
)
_OPTION = _object({"value": _TEXT, "name": _TEXT, "label": _TEXT_OR_NULL})
_INPUT = _object(
    {
        "name": _TEXT,
        "mql_type": _TEXT,
        "default": _TEXT,
        "label": _TEXT_OR_NULL,
        "group": _TEXT_OR_NULL,
        "options": {"type": ["array", "null"], "items": _OPTION},
    }
)
_ANALYSIS = _object(
    {
        "inputs": _list(_INPUT),
        "web_requests": _list(_TEXT),
        "has_dynamic_web_request": _SWITCH,
        "custom_indicators": _list(_TEXT),
        "has_magic_input": _SWITCH,
        "preflight_warnings": _list(_object({"code": _TEXT, "message": _TEXT})),
    }
)
_COMPILE: Json = {
    "entry_file": _TEXT,
    "errors": _COUNT,
    "warnings": _COUNT,
    "diagnostics": _list(_DIAGNOSTIC),
    "compile_ms": _COUNT,
    "analysis": _ANALYSIS,
}
COMPILE_FAILED = _object({"status": {"const": "failed"}, **_COMPILE}, optional=("analysis",))
COMPILED = _object(
    {
        "status": {"const": "compiled"},
        **_COMPILE,
        "file": _TEXT,
        "dll_import": _SWITCH,
        "size": _COUNT,
        "sha256": _SHA256,
        "download_url": _TEXT,
        "expires_at": _TEXT,
    },
    optional=("analysis",),
)
SCAN = _object({"status": {"const": "clean"}, "sha256": _SHA256})
REFUSAL = _object({"error": _TEXT, "message": _TEXT, "entries": _list(_TEXT)}, ("entries",))
