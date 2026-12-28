"""The mock itself: what keeps it in step with the API document, and how it checks the key.

The examples' tests rely on these, so a change to the published API (a new platform, a changed
answer) fails here first, with the reason, rather than somewhere inside an example's run."""

from __future__ import annotations

import hashlib
import re
from typing import Any

import httpx
import pytest
from mock_brokersocket import (
    ACCOUNT,
    CONTROL_PATHS,
    CONTROL_PREFIXES,
    KEY,
    OPENAPI,
    PLATFORM_FILLING_MODES,
    MockBrokersocket,
)
from mock_hosted_eas import (
    COMPILED_PROGRAM,
    DATA_FILE,
    EA_CHART,
    EA_FILE,
    EA_PREVIOUS_SHA256,
    ELIGIBLE_ACCOUNT,
)
from mock_journal import (
    CHECKS,
    CONDITION_TAG,
    HOSTED_EA_TRADE,
    JOURNAL_DAY,
    LOST_TRADE,
    MISTAKE_TAG,
    OPEN_TRADE,
    PLAYBOOK,
    ROUTINE,
    WON_TRADE,
    journal_trade,
)
from mock_partners import PARTNERS_PATH

Json = dict[str, Any]
METHODS = ("get", "post", "put", "patch", "delete")
HEADERS = {"Authorization": f"Bearer {KEY}"}
HOSTED = f"/v1/ea/accounts/{ACCOUNT}"
OPERATIONS = [
    (method, template, operation["operationId"])
    for template, operations in OPENAPI["paths"].items()
    for method, operation in operations.items()
    if method in METHODS
]


def test_models_every_platform_the_api_lists() -> None:
    listed = set(OPENAPI["components"]["schemas"]["Platform"]["enum"])

    assert listed == set(PLATFORM_FILLING_MODES), (
        "the API lists other platforms than the mock models: add the new one to "
        "PLATFORM_FILLING_MODES and the trades it answers, and run the examples on it"
    )


@pytest.mark.parametrize(
    "path",
    [*CONTROL_PATHS, f"/v1/accounts/{ACCOUNT}", "/v1/journal/trades", HOSTED],
)
@pytest.mark.parametrize(
    ("authorization", "error"),
    [
        (None, "missing_api_key"),
        (KEY, "missing_api_key"),  # the key without `Bearer `
        ("Bearer bsk_someoneelses000000000000000000000000000000", "invalid_api_key"),
    ],
)
def test_refuses_a_call_without_the_key_as_the_gateway_does(
    mock: MockBrokersocket, path: str, authorization: str | None, error: str
) -> None:
    headers = {"Authorization": authorization} if authorization is not None else {}

    answer = httpx.get(mock.base_url + path, headers=headers)

    assert (answer.status_code, answer.json()["error"]) == (401, error)
    [call] = mock.calls
    assert (call.path, call.status) == (path, 401)  # kept, so a test can tell it was refused


@pytest.mark.parametrize(
    "path",
    [
        f"{PARTNERS_PATH}/v1/capacity",
        f"{PARTNERS_PATH}/v1/brokers/mt5/servers",
        f"{PARTNERS_PATH}/v1/brokers/mt4/servers",
        f"{PARTNERS_PATH}/v1/accounts",
        f"{PARTNERS_PATH}/v1/webhooks",
    ],
)
@pytest.mark.parametrize(
    "authorization",
    [None, f"Bearer {KEY}"],  # missing, and the workspace API key
)
def test_the_partner_routes_refuse_a_missing_key_and_the_workspace_key(
    mock: MockBrokersocket, path: str, authorization: str | None
) -> None:
    headers = {"Authorization": authorization} if authorization is not None else {}

    answer = httpx.get(mock.base_url + path, headers=headers)

    assert (answer.status_code, answer.json()["error"]) == (401, "invalid_api_key")
    [call] = mock.calls
    assert (call.path, call.status) == (path, 401)


def test_the_document_has_every_operation_the_sdks_have() -> None:
    assert len(OPERATIONS) == 92


# A call of each Journal and Hosted EA operation that takes a body or a query.
IDS = {
    "account": ACCOUNT,
    "trade": LOST_TRADE,
    "date": JOURNAL_DAY,
    "file": EA_FILE,
    "chart": EA_CHART,
    "kind": "experts",
}
QUERIES = {
    "list_journal_trades": {"account": ACCOUNT, "outcome": "loss", "per_page": "10"},
    "journal_stats": {"account": ACCOUNT, "from": "2026-12-01", "tz": "Europe/London"},
    "get_hosted_ea_logs": {"current_run": "true", "limit": "10"},
    "read_hosted_ea_data_file": {"path": DATA_FILE},
    "delete_hosted_ea_data_file": {"path": DATA_FILE},
}
BODIES: dict[str, Json] = {
    "update_journal_trade": {"playbook": PLAYBOOK, "grade": "C", "reviewed": True},
    "update_journal_day": {"debrief": "Waited for the close.", "routine": {ROUTINE[1]: True}},
    "create_ea_compile_url": {"platform": "mt5"},
    "create_ea_upload_url": {
        "files": [{"name": "Trend.ex5", "kind": "expert", "size": 1, "sha256": "0" * 64}]
    },
    "rollback_hosted_ea": {"sha256": EA_PREVIOUS_SHA256},
    "update_hosted_ea_urls": {"urls": ["https://api.example.com"]},
    "attach_hosted_ea_chart": {"symbol": "XAUUSD", "timeframe": "M5"},
    "update_hosted_ea_chart": {"inputs": {"Lots": "0.20"}},
    "update_hosted_ea_auto_trading": {"enabled": False},
    "control_hosted_ea": {"action": "restart"},
}


def call(mock: MockBrokersocket, method: str, path: str, **sent: Any) -> httpx.Response:
    return httpx.request(method, mock.base_url + path, headers=HEADERS, **sent)


def upload(mock: MockBrokersocket, name: str, kind: str, content: bytes) -> tuple[str, Json]:
    """Send one file with its own grant: the upload's id, and the file as a change names it."""
    ref = {"name": name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    granted = call(
        mock, "POST", f"{HOSTED}/uploads", json={"files": [{**ref, "kind": kind}]}
    ).json()
    sent = send_file(granted, granted["files"][0]["grant"], content)
    assert sent.json() == {"status": "clean", "sha256": ref["sha256"]}
    return granted["upload"], ref


def send_file(granted: Json, credential: str, content: bytes) -> httpx.Response:
    headers = {"Authorization": f"Bearer {credential}"}
    return httpx.put(f"{granted['url']}/v1/files", headers=headers, content=content)


@pytest.mark.parametrize(
    ("method", "template", "operation"),
    [published for published in OPERATIONS if published[1].startswith(CONTROL_PREFIXES)],
    ids=lambda value: value if "/" not in value else "",
)
def test_answers_every_journal_and_hosted_ea_operation(
    mock: MockBrokersocket, method: str, template: str, operation: str
) -> None:
    body = BODIES.get(operation)
    if operation in ("attach_hosted_ea", "replace_hosted_ea"):
        upload_id, file = upload(mock, "Trend.ex5", "expert", COMPILED_PROGRAM)
        body = {"upload": upload_id, "file": file}
    elif operation == "commit_hosted_ea_data_file":
        upload_id, file = upload(mock, "levels.csv", "data_file", b"level\n")
        body = {"upload": upload_id, "file": {**file, "path": "state/new.csv"}}
    path = re.sub(r"{(\w+)}", lambda name: IDS.get(name[1], name[1]), template)

    answer = call(mock, method.upper(), path, params=QUERIES.get(operation), json=body)

    # The mock checks the query, body and answer against the document as it answers.
    assert mock.problems == [], (
        f"the API publishes {operation} ({method.upper()} {template}) in a way the mock doesn't "
        "model: answer it in mock_journal.py or mock_hosted_eas.py"
    )
    assert answer.status_code == 200, answer.text


@pytest.mark.parametrize(
    ("method", "path", "sent"),
    [
        ("GET", "/v1/journal/trades", {"params": {"account": "acc_someone_elses"}}),
        ("GET", "/v1/journal/stats", {"params": {"account": "acc_someone_elses"}}),
        ("GET", "/v1/journal/trades/jt_unknown", {}),
        ("PATCH", "/v1/journal/trades/jt_unknown", {"json": {"grade": "A"}}),
        ("GET", "/v1/ea/accounts/acc_someone_elses", {}),
        ("DELETE", f"{HOSTED}/files/unknown", {}),
        ("PUT", f"{HOSTED}/charts/unknown", {"json": {"paused": True}}),
        ("GET", f"{HOSTED}/data-files/content", {"params": {"path": "unknown.csv"}}),
    ],
)
def test_an_unknown_id_is_not_found(
    mock: MockBrokersocket, method: str, path: str, sent: Json
) -> None:
    answer = call(mock, method, path, **sent)

    assert (answer.status_code, answer.json()["error"]) == (404, "not_found")


def test_reports_a_body_or_query_the_api_does_not_take(mock: MockBrokersocket) -> None:
    call(mock, "PATCH", f"/v1/journal/trades/{WON_TRADE}", json={"grades": "A"})
    call(mock, "PATCH", f"/v1/journal/trades/{WON_TRADE}", content=b"\xff\x00 not JSON")
    call(mock, "GET", "/v1/journal/trades", params={"per_page": "1000", "perPage": "5"})
    call(mock, "GET", "/v1/journal/unknown")

    body, not_json, query, unknown = mock.problems
    assert "'grades' was unexpected" in body
    assert "is not of type 'object'" in not_json
    assert "there is no perPage parameter; per_page: 1000 is greater than" in query
    assert unknown == "the mock doesn't answer GET /v1/journal/unknown"
    mock.problems.clear()


def test_the_journal_figures_follow_the_trades(mock: MockBrokersocket) -> None:
    listed = call(mock, "GET", "/v1/journal/trades").json()
    assert [trade["id"] for trade in listed["trades"]] == [
        OPEN_TRADE,
        WON_TRADE,
        LOST_TRADE,
        HOSTED_EA_TRADE,
    ]
    totals = listed["totals"]
    assert (totals["trades"], totals["wins"], totals["losses"]) == (3, 2, 1)
    assert (totals["net"], totals["currency"]) == (79.4, "USD")
    stats = call(mock, "GET", "/v1/journal/stats").json()
    assert stats["totals"] == totals
    assert sum(source["net"] for source in stats["sources"]) == pytest.approx(79.4)
    assert [(m["name"], m["net"]) for m in stats["mistakes"]] == [("Moved SL", -21.7)]

    euros = journal_trade(ACCOUNT, "jt_euros", currency="EUR")
    mock.broker.journal_trades.append(euros)

    mixed = call(mock, "GET", "/v1/journal/stats").json()
    assert mixed["totals"]["currencies"] == ["EUR", "USD"]
    assert mixed["totals"]["net"] is mixed["symbols"][0]["net"] is None
    only = call(mock, "GET", "/v1/journal/trades", params={"currency": "EUR"}).json()
    assert [trade["id"] for trade in only["trades"]] == ["jt_euros"]


def test_a_review_changes_the_trade(mock: MockBrokersocket) -> None:
    path = f"/v1/journal/trades/{LOST_TRADE}"
    review = {
        "playbook": PLAYBOOK,
        "checks": {CHECKS[0]: True},
        "tags": [CONDITION_TAG, MISTAKE_TAG],
        "notes": {"takeaway": "Leave the stop."},
        "reviewed": True,
    }

    changed = call(mock, "PATCH", path, json=review).json()["trade"]

    assert call(mock, "GET", path).json()["trade"] == changed
    assert (changed["playbook"]["id"], changed["reviewed"]) == (PLAYBOOK, True)
    assert changed["checks"] == {"done": 1, "total": 2}
    assert [tag["id"] for tag in changed["tags"]] == [MISTAKE_TAG, CONDITION_TAG]
    assert changed["notes"]["takeaway"] == "Leave the stop."
    refused = call(mock, "PATCH", f"/v1/journal/trades/{OPEN_TRADE}", json={"reviewed": True})
    assert (refused.status_code, list(refused.json()["errors"])) == (422, ["reviewed"])


def test_an_unpaid_account_still_reads_and_stops(mock: MockBrokersocket) -> None:
    mock.broker.eas_unpaid = True
    file = {"name": "Trend.ex5", "kind": "expert", "size": 1, "sha256": "0" * 64}

    refused = [
        call(mock, "POST", f"{HOSTED}/uploads", json={"files": [file]}),
        call(mock, "POST", f"{HOSTED}/actions", json={"action": "resume"}),
        call(mock, "PUT", f"{HOSTED}/charts/{EA_CHART}", json={"allow_trading": True}),
    ]

    for answer in refused:
        assert (answer.status_code, answer.json()["error"]) == (402, "payment_required")
    shown = call(mock, "GET", HOSTED).json()
    assert (shown["status"], shown["payment_due"]["cents"]) == ("billing_hold", 300)
    paused = call(mock, "POST", f"{HOSTED}/actions", json={"action": "pause"})
    assert paused.json() == {"ok": True}


def test_the_first_ea_makes_an_eligible_account_a_hosted_one(mock: MockBrokersocket) -> None:
    path = f"/v1/ea/accounts/{ELIGIBLE_ACCOUNT}"
    digest = hashlib.sha256(COMPILED_PROGRAM).hexdigest()
    file = {"name": "Trend.ex5", "size": len(COMPILED_PROGRAM), "sha256": digest}
    body = {"files": [{**file, "kind": "expert"}]}
    granted = call(mock, "POST", f"{path}/uploads", json=body).json()
    attach: Json = {
        "upload": granted["upload"],
        "file": file,
        "charts": [{"symbol": "EURUSD", "timeframe": "H1"}],
    }

    early = call(mock, "POST", f"{path}/files", json=attach)
    send_file(granted, granted["files"][0]["grant"], COMPILED_PROGRAM)
    attached = call(mock, "POST", f"{path}/files", json=attach)

    assert early.status_code == 422, "the file hadn't arrived"
    [ea] = call(mock, "GET", path).json()["files"]
    assert ea["id"] == attached.json()["file_id"]
    [chart] = ea["charts"]
    assert (chart["allow_trading"], chart["report"]["state"]) == (False, "running")
    listed = call(mock, "GET", "/v1/ea/accounts").json()
    assert [row["id"] for row in listed["accounts"]] == [ACCOUNT, ELIGIBLE_ACCOUNT]
    assert listed["eligible"] == []


def compile_grant(mock: MockBrokersocket) -> Json:
    return call(mock, "POST", "/v1/ea/compile-url", json={"platform": "mt5"}).json()


def compile_source(granted: Json, credential: str) -> httpx.Response:
    return httpx.post(
        granted["compile_url"],
        headers={"Authorization": f"Bearer {credential}"},
        files=[
            ("source", ("Experts/Trend.mq5", b"void OnTick() {}")),
            ("source", ("Include/Risk.mqh", b"\xff\xfe")),
        ],
        data={"entry_file": "Experts/Trend.mq5"},
    )


def test_compiles_and_downloads_with_the_grant(mock: MockBrokersocket) -> None:
    mock.broker.compile_failures = 1
    granted = compile_grant(mock)

    failed = compile_source(granted, granted["grant"]).json()
    compiled = compile_source(granted, granted["grant"]).json()
    program = httpx.get(compiled["download_url"]).content

    assert (failed["status"], failed["errors"]) == ("failed", 1)
    assert failed["diagnostics"][0]["file"] == "Experts/Trend.mq5"
    assert (compiled["status"], compiled["file"]) == ("compiled", "Trend.ex5")
    assert program == COMPILED_PROGRAM
    assert hashlib.sha256(program).hexdigest() == compiled["sha256"]
    assert mock.calls[1].body == {
        "sources": [
            {"name": "Experts/Trend.mq5", "content": b"void OnTick() {}"},
            {"name": "Include/Risk.mqh", "content": b"\xff\xfe"},
        ],
        "entry_file": "Experts/Trend.mq5",
    }


def test_the_services_refuse_the_api_key(mock: MockBrokersocket) -> None:
    granted = compile_grant(mock)
    compiled = compile_source(granted, granted["grant"]).json()
    ref = {"name": "Trend.ex5", "size": compiled["size"], "sha256": compiled["sha256"]}
    body = {"files": [{**ref, "kind": "expert"}]}
    grants = call(mock, "POST", f"{HOSTED}/uploads", json=body).json()
    assert mock.problems == []

    answers = [compile_source(granted, KEY), send_file(grants, KEY, COMPILED_PROGRAM)]
    httpx.get(compiled["download_url"], headers=HEADERS)

    for answer in answers:
        assert (answer.status_code, answer.json()["error"]) == (401, "invalid_grant")
    assert [problem.partition(": ")[2] for problem in mock.problems] == [
        "a compile without its own grant",
        "a service was sent the API key",
        "an upload without its own grant",
        "a service was sent the API key",
        "a download carries no Authorization header",
        "a service was sent the API key",
    ]
    mock.problems.clear()


def test_a_grant_stores_only_the_file_it_was_made_for(mock: MockBrokersocket) -> None:
    contents = {"Trend.ex5": b"trend", "Bands.ex5": b"bands"}
    body = {
        "files": [
            {
                "name": name,
                "kind": "expert" if name == "Trend.ex5" else "indicator",
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            for name, content in contents.items()
        ]
    }
    granted = call(mock, "POST", f"{HOSTED}/uploads", json=body).json()
    trend, _ = (file["grant"] for file in granted["files"])

    answers = [
        send_file(granted, trend, b"bands"),
        send_file(granted, trend, b"trend, changed"),
        send_file(granted, "made-up", b"trend"),
        httpx.put(f"{granted['url']}/v1/files", content=b"trend"),
    ]

    assert [(a.status_code, a.json()["error"]) for a in answers] == [
        (422, "file_mismatch"),
        (422, "file_mismatch"),
        (401, "invalid_grant"),
        (401, "invalid_grant"),
    ]
    reused, changed, made_up, missing = mock.problems
    assert "the grant for Trend.ex5 was used to send Bands.ex5" in reused
    assert "Trend.ex5 isn't the size and SHA-256 declared" in changed
    assert made_up == missing
    assert "an upload without its own grant" in missing
    mock.problems.clear()
