"""An account's trading rules, their live status and a preview, read with the API key. It changes
nothing.

`list_rules()`, `rule_status()` and `preview_rule()` return the API's answers whole, as the SDK's
types from `brokersocket.types`, to use in your own code.
"""

from __future__ import annotations

import os
from typing import cast

from brokersocket import Brokersocket
from brokersocket.types import (
    PreviewRule,
    RuleAccountStatus,
    RuleKillSwitchLock,
    RuleList,
    RulePreview,
    RuleStatusList,
)

ACCOUNT = os.environ["BROKERSOCKET_ACCOUNT"]


def list_rules(client: Brokersocket, account: str) -> RuleList:
    """Every rule on one account."""
    return client.rules.list(account=account)


def rule_status(client: Brokersocket, account: str) -> RuleStatusList:
    """How the account's rules stand now, as its host last answered."""
    return client.rules.status(account=account)


def preview_rule(client: Brokersocket, account: str) -> RulePreview:
    """Check a daily loss account rule without saving it."""
    body: PreviewRule = {
        "account": account,
        "template": "daily_loss",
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
    }
    # Preview stores nothing. `client.rules.create` with the same fields and `monitor_only: True`
    # would save it as a dry run, which records what it would do and changes nothing. A live
    # account rule closes positions and locks the account when its limit is reached.
    return client.rules.preview(body)


def print_rules(rules: RuleList) -> None:
    print(f"Rules: {len(rules['rules'])}")
    for rule in rules["rules"]:
        dry_run = "yes" if rule["monitor_only"] else "no"
        print(f'  {rule["id"]} "{rule["name"]}": {rule["status"]}, dry run: {dry_run}')
        print(f"    {rule['summary']['sentence']}")


def describe_lock(lock: RuleKillSwitchLock) -> str:
    if lock["source"] == "rule" and lock["name"] is not None:
        return f'rule "{lock["name"]}": {lock["message"]}'
    return f"{lock['source']}: {lock['message']}"


def meter_unit(unit: str, currency: str | None) -> str:
    if unit == "money":
        return f" {currency}" if currency is not None else ""
    if unit == "lots":
        return " lots"
    return ""


def print_rule_states(status: RuleAccountStatus) -> None:
    print(f"  Rule states: {len(status['rules'])}")
    for rule in status["rules"]:
        print(f"    {rule['rule']}: {rule['state']}")
        for meter in rule["meters"]:
            # A meter's limit or used can be null when its engine didn't measure it: never show
            # either as 0.
            limit = cast(float | None, meter["limit"])
            used = cast(float | None, meter["used"])
            if limit is None:
                continue
            used_text = "not known" if used is None else f"{used:g}"
            unit = meter_unit(meter["unit"], status["currency"])
            print(f"      {meter['kind']}: {used_text} of {limit:g}{unit} used")


def print_rule_status(status: RuleStatusList) -> None:
    for account in status["accounts"]:
        info = account["account"]
        print(f"Status for {info['id']} ({info['name']}):")
        answered = "yes" if account["answered"] else "no"
        connected = "yes" if account["connected"] else "no"
        print(f"  Host answered: {answered}")
        print(f"  Terminal connected: {connected}")
        if account["answered"]:
            balance, equity, currency = account["balance"], account["equity"], account["currency"]
            if balance is None or equity is None or currency is None:
                print("  Balance, equity and currency: not known")
            else:
                print(f"  Balance {balance} {currency}, equity {equity} {currency}")
        else:
            print("  Balance, equity and currency: not known (the account's host did not answer)")
        kill_switch = account["kill_switch"]
        if kill_switch is None:
            print("  Kill switch: not known")
        elif not kill_switch["engaged"]:
            print("  Kill switch: off")
        else:
            print("  Kill switch: engaged")
            for lock in kill_switch["locks"]:
                print(f"    {describe_lock(lock)}")
        print_rule_states(account)


def print_preview(preview: RulePreview) -> None:
    print("Preview (nothing is saved):")
    summary = preview["summary"]
    if summary is None:
        print("  Sentence: none (fix the errors below)")
    else:
        print(f"  Sentence: {summary['sentence']}")
    if preview["warnings"]:
        print("  Warnings:")
        for warning in preview["warnings"]:
            print(f"    - {warning}")
    else:
        print("  Warnings: none")
    if preview["errors"]:
        print("  Errors:")
        for path, messages in preview["errors"].items():
            for message in messages:
                print(f"    {path}: {message}")
    else:
        print("  Errors: none")


def main() -> None:
    # Reads the API key env. BROKERSOCKET_BASE_URL is only for tests against a local mock.
    with Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL")) as client:
        rules = list_rules(client, ACCOUNT)
        status = rule_status(client, ACCOUNT)
        preview = preview_rule(client, ACCOUNT)
    print_rules(rules)
    print()
    print_rule_status(status)
    print()
    print_preview(preview)


if __name__ == "__main__":
    main()
