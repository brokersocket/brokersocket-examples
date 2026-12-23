"""python/rules and node/rules: the same read-only rule listing, status and preview, on both."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from conftest import Run
from mock_brokersocket import ACCOUNT, KEY, MockBrokersocket, body_errors

EXAMPLES = ["python/rules/rules.py", "node/rules/rules.ts"]


@pytest.fixture(params=EXAMPLES)
def rules(request: pytest.FixtureRequest, run: Callable[..., Run]) -> Callable[[], Run]:
    example: str = request.param
    return lambda: run(example)


def assert_only_read(mock: MockBrokersocket) -> None:
    """One list, one status and one preview, in that order, and nothing else."""
    assert [(call.method, call.path) for call in mock.calls] == [
        ("GET", "/v1/rules"),
        ("GET", "/v1/rules/status"),
        ("POST", "/v1/rules/preview"),
    ]
    assert all(call.status == 200 for call in mock.calls)
    list_call, status_call, preview_call = mock.calls
    assert list_call.query == {"account": ACCOUNT}
    assert status_call.query == {"account": ACCOUNT}
    assert preview_call.query == {}
    assert preview_call.body["account"] == ACCOUNT


def test_lists_status_and_previews_without_changing_anything(
    mock: MockBrokersocket, rules: Callable[[], Run]
) -> None:
    result = rules()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert f"Rules: {len(mock.broker.rules)}" in result.stdout
    for rule in mock.broker.rules:
        assert f'{rule["id"]} "{rule["name"]}": {rule["status"]}, dry run: no' in result.stdout
        assert rule["summary"]["sentence"] in result.stdout
    assert "Host answered: yes" in result.stdout
    assert "Terminal connected: yes" in result.stdout
    assert "Balance 10000 USD, equity 10000 USD" in result.stdout
    assert "Kill switch: off" in result.stdout
    for rule in mock.broker.rules:
        assert f"    {rule['id']}: watching" in result.stdout
    assert "daily_loss: 0 of 400 USD used" in result.stdout
    assert "Preview (nothing is saved):" in result.stdout
    assert "Warnings: none" in result.stdout
    assert "Errors: none" in result.stdout
    assert KEY not in result.output


def test_preview_checks_a_daily_loss_account_rule(
    mock: MockBrokersocket, rules: Callable[[], Run]
) -> None:
    result = rules()

    assert result.code == 0, result.output
    assert_only_read(mock)
    body: dict[str, Any] = mock.calls[2].body
    assert body_errors("/v1/rules/preview", "POST", body) == []
    assert body["template"] == "daily_loss"
    definition = body["definition"]
    assert definition["scope"] == {"type": "account"}
    [stage] = definition["stages"]
    assert stage["when"] == {
        "type": "daily_loss",
        "unit": "percent",
        "value": 4,
        "basis": "higher",
    }
    assert stage["then"] == [{"type": "flatten"}, {"type": "lock"}]
    assert definition["reset"] == {"zone": "America/New_York", "time": "17:00", "auto_lift": True}
    assert definition["warn_at_percent"] == 80


def test_shows_a_dry_run_and_a_rule_holding_a_lock(
    mock: MockBrokersocket, rules: Callable[[], Run]
) -> None:
    position_rule, account_rule = mock.broker.rules
    position_rule["status"] = "dry_run"
    position_rule["monitor_only"] = True
    account_rule["status"] = "locked"
    account_rule["lock"] = {
        "locked_at": "2026-12-23T14:35:30.000Z",
        "auto_lift_at": "2026-12-23T22:00:00.000Z",
        "message": "Daily loss limit reached.",
    }
    mock.broker.rule_meters[account_rule["id"]][0].update(
        limit=1000000.5,
        used=12345.67,
        remaining=987654.83,
        value=-12345.67,
    )

    result = rules()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert (
        f'{position_rule["id"]} "{position_rule["name"]}": dry_run, dry run: yes' in result.stdout
    )
    assert f"    {position_rule['id']}: dry_run" in result.stdout
    assert f"    {account_rule['id']}: locked" in result.stdout
    assert "Kill switch: engaged" in result.stdout
    assert 'rule "Daily loss limit": Daily loss limit reached.' in result.stdout
    assert "daily_loss: 12345.67 of 1000000.5 USD used" in result.stdout


def test_says_figures_are_not_known_when_the_host_did_not_answer(
    mock: MockBrokersocket, rules: Callable[[], Run]
) -> None:
    mock.broker.rules_answered = False

    result = rules()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert "Host answered: no" in result.stdout
    assert "Terminal connected: no" in result.stdout
    assert "not known" in result.stdout
    assert "Kill switch: not known" in result.stdout
    assert "Balance 0" not in result.stdout
    assert "equity 0" not in result.stdout
    assert "daily_loss:" not in result.stdout
    assert "None" not in result.stdout
    assert "null" not in result.stdout


def test_prints_preview_warnings_and_errors(
    mock: MockBrokersocket, rules: Callable[[], Run]
) -> None:
    mock.broker.preview_warnings = ["Check the reset time."]
    mock.broker.preview_errors = {"stages.0.when.value": ["Set a daily loss above 0."]}

    result = rules()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert "Sentence: none (fix the errors below)" in result.stdout
    assert "Warnings:" in result.stdout
    assert "Check the reset time." in result.stdout
    assert "Errors:" in result.stdout
    assert "stages.0.when.value: Set a daily loss above 0." in result.stdout


def test_says_when_the_account_has_no_rules(
    mock: MockBrokersocket, rules: Callable[[], Run]
) -> None:
    mock.broker.rules = []
    mock.broker.rule_meters = {}

    result = rules()

    assert result.code == 0, result.output
    assert_only_read(mock)
    assert "Rules: 0" in result.stdout
    assert "Rule states: 0" in result.stdout
    assert "Host answered: yes" in result.stdout
    assert (
        "Sentence: At a daily loss of 4% from the higher of day-start balance and equity"
        in result.stdout
    )
