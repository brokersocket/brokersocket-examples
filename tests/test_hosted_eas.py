"""python/hosted-eas and node/hosted-eas: the same hosted EA listing, compilation and download,
and opt-in upload scan, on both."""

from __future__ import annotations

import hashlib
from collections.abc import Callable

import pytest
from conftest import ROOT, Run
from mock_brokersocket import ACCOUNT, KEY, MockBrokersocket
from mock_hosted_eas import (
    COMPILE_PATH,
    COMPILED_PROGRAM,
    DOWNLOAD_PATH,
    ELIGIBLE_ACCOUNT,
    UPLOAD_FILE_PATH,
)

EXAMPLES = ["python/hosted-eas/hosted_eas.py", "node/hosted-eas/hosted-eas.ts"]
UPLOADS_PATH = f"/v1/ea/accounts/{ACCOUNT}/uploads"
COMPILED_NAME = "sample.ex5"
COMPILED_SHA256 = hashlib.sha256(COMPILED_PROGRAM).hexdigest()
CHANGE_ENDPOINTS = ("/files", "/charts", "/autotrading", "/actions", "/data-files")


@pytest.fixture(params=EXAMPLES)
def hosted_eas(request: pytest.FixtureRequest, run: Callable[..., Run]) -> Callable[..., Run]:
    example: str = request.param
    return lambda *args, **env: run(example, *args, **env)


def assert_nothing_changed(mock: MockBrokersocket) -> None:
    """No call to files, charts, autotrading, actions or data-files, and no trades."""
    for call in mock.calls:
        if call.path.startswith("/v1/ea/"):
            for endpoint in CHANGE_ENDPOINTS:
                assert endpoint not in call.path, f"{call.method} {call.path}"
        if call.path.startswith("/mock-services/"):
            assert (
                call.path == COMPILE_PATH
                or call.path.startswith(DOWNLOAD_PATH)
                or call.path == UPLOAD_FILE_PATH
            ), f"{call.method} {call.path}"
    assert mock.trades() == []


def secrets_from(mock: MockBrokersocket) -> list[str]:
    """Every secret the answers gave out, read from the calls' answers."""
    secrets = [KEY]
    for call in mock.calls:
        answer = call.answer
        if not isinstance(answer, dict):
            continue
        if call.path == "/v1/ea/compile-url" and call.status == 200:
            secrets += [answer["grant"], answer["compile_url"]]
        elif call.path == COMPILE_PATH and answer.get("status") == "compiled":
            secrets.append(answer["download_url"])
        elif call.path == UPLOADS_PATH and call.status == 200:
            secrets.append(answer["url"])
            secrets += [entry["grant"] for entry in answer["files"]]
        elif call.method == "GET" and call.path == f"/v1/ea/accounts/{ACCOUNT}":
            for file in answer["files"]:
                secrets += file["urls"]
                for chart in file["charts"]:
                    secrets += list(chart["inputs"])
                    secrets += list(chart["inputs"].values())
    return [secret for secret in secrets if secret]


def assert_no_secrets(mock: MockBrokersocket, result: Run) -> None:
    for secret in secrets_from(mock):
        assert secret not in result.output, f"printed a secret: {secret}"


def assert_default_calls(mock: MockBrokersocket) -> None:
    """List, get, compile-url, compile and download, in that order, and nothing else."""
    calls = [(call.method, call.path) for call in mock.calls]
    assert calls[:4] == [
        ("GET", "/v1/ea/accounts"),
        ("GET", f"/v1/ea/accounts/{ACCOUNT}"),
        ("POST", "/v1/ea/compile-url"),
        ("POST", COMPILE_PATH),
    ]
    assert len(calls) == 5
    assert calls[4][0] == "GET"
    assert calls[4][1].startswith(DOWNLOAD_PATH)
    assert all(call.status == 200 for call in mock.calls)
    assert mock.calls[2].body == {"platform": "mt5"}
    compile_call = mock.calls[3]
    assert compile_call.body["entry_file"] is None
    assert mock.calls[4].answer == COMPILED_PROGRAM


def test_lists_reads_compiles_and_downloads_without_changing_anything(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    result = hosted_eas()

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    assert_default_calls(mock)
    assert "Hosted accounts: 1" in result.stdout
    assert f"  {ACCOUNT}: mt5, enabled, charts: 1 (1 running, 0 failed)" in result.stdout
    assert "Eligible accounts: 1" in result.stdout
    assert f"  {ELIGIBLE_ACCOUNT}: mt5, can attach now: yes" in result.stdout
    assert f"Account {ACCOUNT} (ExampleBroker-Demo, 5058427372): enabled" in result.stdout
    assert "  AutoTrading: on" in result.stdout
    assert "  EAs: 1" in result.stdout
    assert "    Grid.ex5" in result.stdout
    assert "      EURUSD H1: running, may trade: no" in result.stdout
    assert "Compile: compiled (sample.mq5): errors 0, warnings 1, 1400 ms" in result.stdout
    assert "sample.mq5:67:5 warning: possible loss of data due to type conversion" in result.stdout
    assert (
        f"Downloaded {COMPILED_NAME}: {len(COMPILED_PROGRAM)} bytes, SHA-256 {COMPILED_SHA256}"
        in result.stdout
    )
    assert "Not uploaded" in result.stdout
    assert "Uploaded" not in result.stdout
    assert_no_secrets(mock, result)


def test_the_source_sent_is_the_sample_and_trades_nothing(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    result = hosted_eas()

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    sent_source = mock.calls[3].body["sources"][0]["content"]
    python_sample = (ROOT / "python/hosted-eas/sample.mq5").read_bytes()
    node_sample = (ROOT / "node/hosted-eas/sample.mq5").read_bytes()
    assert python_sample == node_sample == sent_source
    assert mock.calls[3].body["sources"] == [{"name": "sample.mq5", "content": sent_source}]
    for forbidden in (b"CTrade", b"OrderSend", b"OrderBuy", b"OrderSell", b"PositionOpen"):
        assert forbidden not in sent_source
    assert b"OnInit" in sent_source and b"OnTick" in sent_source
    assert b"Print(" in sent_source


def test_upload_sends_the_compiled_program_to_be_scanned_and_attaches_nothing(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    result = hosted_eas("--upload")

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    calls = [(call.method, call.path) for call in mock.calls]
    assert calls[:4] == [
        ("GET", "/v1/ea/accounts"),
        ("GET", f"/v1/ea/accounts/{ACCOUNT}"),
        ("POST", "/v1/ea/compile-url"),
        ("POST", COMPILE_PATH),
    ]
    assert calls[4][0] == "GET" and calls[4][1].startswith(DOWNLOAD_PATH)
    assert calls[5:] == [("POST", UPLOADS_PATH), ("PUT", UPLOAD_FILE_PATH)]
    assert all(call.status == 200 for call in mock.calls)
    upload_grant = mock.calls[5]
    assert upload_grant.body == {
        "files": [
            {
                "name": COMPILED_NAME,
                "kind": "expert",
                "size": len(COMPILED_PROGRAM),
                "sha256": COMPILED_SHA256,
            }
        ]
    }
    put_file = mock.calls[6]
    assert put_file.body == COMPILED_PROGRAM
    assert f"Uploaded {COMPILED_NAME}: scan clean, SHA-256 {COMPILED_SHA256}" in result.stdout
    assert "Not uploaded" not in result.stdout
    assert len(mock.broker.hosted_accounts[0]["files"]) == 1
    assert_no_secrets(mock, result)


def test_compile_failure_prints_diagnostics_and_stops_with_no_download_or_upload(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    mock.broker.compile_failures = 1

    result = hosted_eas("--upload")

    assert result.code == 1
    assert_nothing_changed(mock)
    assert [(call.method, call.path) for call in mock.calls] == [
        ("GET", "/v1/ea/accounts"),
        ("GET", f"/v1/ea/accounts/{ACCOUNT}"),
        ("POST", "/v1/ea/compile-url"),
        ("POST", COMPILE_PATH),
    ]
    assert "Compile: failed (sample.mq5): errors 1, warnings 1, 1400 ms" in result.stdout
    assert "sample.mq5:42:5 error: undeclared identifier 'LotSize'" in result.stdout
    assert "sample.mq5:67:5 warning: possible loss of data due to type conversion" in result.stdout
    assert "Downloaded" not in result.stdout
    assert "Uploaded" not in result.stdout
    assert_no_secrets(mock, result)


def test_unpaid_account_with_upload_says_so_plainly_and_uploads_nothing(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    mock.broker.eas_unpaid = True

    result = hosted_eas("--upload")

    assert result.code == 1
    assert_nothing_changed(mock)
    calls = [(call.method, call.path) for call in mock.calls]
    assert len(calls) == 6
    assert calls[:4] == [
        ("GET", "/v1/ea/accounts"),
        ("GET", f"/v1/ea/accounts/{ACCOUNT}"),
        ("POST", "/v1/ea/compile-url"),
        ("POST", COMPILE_PATH),
    ]
    assert calls[4][0] == "GET" and calls[4][1].startswith(DOWNLOAD_PATH)
    assert calls[5] == ("POST", UPLOADS_PATH)
    assert mock.calls[5].status == 402
    assert "open its Hosted EA page in the dashboard" in result.output
    assert "Uploaded" not in result.stdout
    assert "Traceback" not in result.output
    assert "payment_required" not in result.output
    assert "not known" in result.stdout
    assert "None" not in result.output
    assert "null" not in result.output
    assert_no_secrets(mock, result)


def test_upload_without_an_account_stops_before_any_call(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    result = hosted_eas("--upload", BROKERSOCKET_ACCOUNT="")

    assert result.code == 1
    assert_nothing_changed(mock)
    assert mock.calls == []
    assert "Set BROKERSOCKET_ACCOUNT to an MT5 account id" in result.output
    assert_no_secrets(mock, result)


def test_runs_without_an_account_when_not_uploading(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    result = hosted_eas(BROKERSOCKET_ACCOUNT="")

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    assert_default_calls(mock)
    assert_no_secrets(mock, result)


def test_prints_when_there_are_no_hosted_accounts(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    mock.broker.hosted_accounts = []
    mock.broker.eligible_accounts = []

    result = hosted_eas()

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    calls = [(call.method, call.path) for call in mock.calls]
    assert calls[:3] == [
        ("GET", "/v1/ea/accounts"),
        ("POST", "/v1/ea/compile-url"),
        ("POST", COMPILE_PATH),
    ]
    assert len(calls) == 4
    assert calls[3][0] == "GET" and calls[3][1].startswith(DOWNLOAD_PATH)
    assert "Hosted accounts: 0" in result.stdout
    assert "Eligible accounts: 0" in result.stdout
    assert "Account " not in result.stdout
    assert_no_secrets(mock, result)


def test_prints_not_known_for_missing_values(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    mock.broker.hosted_accounts[0]["auto_trading"] = None
    chart = mock.broker.hosted_accounts[0]["files"][0]["charts"][0]
    chart["report"] = None
    chart["allow_trading"] = True
    mock.broker.eligible_accounts[0]["can_attach_now"] = False

    result = hosted_eas()

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    assert "AutoTrading: not known" in result.stdout
    assert "EURUSD H1: not known, may trade: yes" in result.stdout
    assert "can attach now: no" in result.stdout
    assert "None" not in result.output
    assert "null" not in result.output
    assert_no_secrets(mock, result)


def test_never_prints_chart_inputs_or_webrequest_urls(
    mock: MockBrokersocket, hosted_eas: Callable[..., Run]
) -> None:
    file = mock.broker.hosted_accounts[0]["files"][0]
    file["urls"] = ["https://private.example/hook?token=url-secret-4b7a"]
    file["charts"][0]["inputs"] = {"LicenceKey": "licence-secret-9f2c"}

    result = hosted_eas()

    assert result.code == 0, result.output
    assert_nothing_changed(mock)
    assert "licence-secret-9f2c" not in result.output
    assert "url-secret-4b7a" not in result.output
    assert "LicenceKey" not in result.output
    assert_no_secrets(mock, result)


def test_both_languages_print_the_same_text(
    mock: MockBrokersocket, run: Callable[..., Run]
) -> None:
    python = run(EXAMPLES[0])
    node = run(EXAMPLES[1])

    assert python.code == node.code == 0
    assert python.stdout == node.stdout
    assert python.stderr == node.stderr == ""
    assert_nothing_changed(mock)
