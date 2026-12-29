"""Hosted EAs: list the hosted accounts, inspect their charts, compile sample.mq5, download the
program and, with --upload, send it to be scanned.

It never attaches, replaces, controls or changes anything on an account. `list()`, `get()`,
`compile()` and `download_compiled()` return the SDK's types from `brokersocket.types`, to use in
your own code.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import sys
from typing import NoReturn

from brokersocket import Brokersocket, PaymentRequired
from brokersocket.types import (
    EaAccountList,
    EaCompileResult,
    EaDetail,
    EaUploaded,
)

SAMPLE = pathlib.Path(__file__).resolve().parent / "sample.mq5"
UNPAID = (
    "Hosted EAs on this account aren't paid for: open its Hosted EA page in the dashboard, "
    "then try again."
)


def stop(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


def on_off(value: bool | None) -> str:
    if value is None:
        return "not known"
    return "on" if value else "off"


def print_accounts(listing: EaAccountList) -> None:
    print(f"Hosted accounts: {len(listing['accounts'])}")
    for account in listing["accounts"]:
        print(
            f"  {account['id']}: {account['platform']}, {account['status']}, "
            f"charts: {account['chart_count']} ({account['active_charts']} running, "
            f"{account['failed_charts']} failed)"
        )
    print(f"Eligible accounts: {len(listing['eligible'])}")
    for account in listing["eligible"]:
        can_attach = "yes" if account["can_attach_now"] else "no"
        print(f"  {account['id']}: {account['platform']}, can attach now: {can_attach}")


def print_account(account: EaDetail) -> None:
    print(f"Account {account['id']} ({account['server']}, {account['login']}): {account['status']}")
    print(f"  AutoTrading: {on_off(account['auto_trading'])}")
    print(f"  EAs: {len(account['files'])}")
    for file in account["files"]:
        print(f"    {file['name']} ({file['id']}):")
        # Chart inputs can hold license keys and an EA's WebRequest URLs are private: print
        # neither.
        for chart in file["charts"]:
            report = chart["report"]
            state = "not known" if report is None else report["state"]
            may_trade = "yes" if chart["allow_trading"] else "no"
            print(f"      {chart['symbol']} {chart['timeframe']}: {state}, may trade: {may_trade}")


def print_compile(result: EaCompileResult) -> None:
    print(
        f"Compile: {result['status']} ({result['entry_file']}): errors {result['errors']}, "
        f"warnings {result['warnings']}, {result['compile_ms']} ms"
    )
    for diagnostic in result["diagnostics"]:
        line = "not known" if diagnostic["line"] is None else diagnostic["line"]
        column = "not known" if diagnostic["column"] is None else diagnostic["column"]
        print(
            f"  {diagnostic['file']}:{line}:{column} {diagnostic['severity']}: "
            f"{diagnostic['message']}"
        )


def print_uploaded(uploaded: EaUploaded) -> None:
    for file, scan in zip(uploaded["files"], uploaded["scans"], strict=True):
        print(f"Uploaded {file['name']}: scan {scan['status']}, SHA-256 {scan['sha256']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="List, compile and download hosted EAs.")
    parser.add_argument(
        "--upload",
        action="store_true",
        help="also upload the compiled program for scanning (attaches nothing)",
    )
    options = parser.parse_args()
    account = os.environ.get("BROKERSOCKET_ACCOUNT")
    if options.upload and not account:
        stop("Set BROKERSOCKET_ACCOUNT to an MT5 account id (see .env.example) to upload.")

    # BROKERSOCKET_BASE_URL is only for tests against a local mock; leave it unset.
    with Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL")) as client:
        listing = client.hosted_eas.list()
        print_accounts(listing)
        print()
        for row in listing["accounts"]:
            print_account(client.hosted_eas.get(row["id"]))
            print()

        source = SAMPLE.read_bytes()
        compiled = client.hosted_eas.compile(
            [{"name": SAMPLE.name, "content": source}],
            platform="mt5",
        )
        # The compile grant and compile_url, the download_url, and the upload grants and url are
        # secrets: whoever holds a grant or a link can use it until it expires, so never print
        # them.
        print_compile(compiled)
        if compiled["status"] == "failed":
            sys.exit(1)

        program = client.hosted_eas.download_compiled(compiled["download_url"])
        digest = hashlib.sha256(program).hexdigest()
        print(f"Downloaded {compiled['file']}: {len(program)} bytes, SHA-256 {digest}")

        if options.upload and account is not None:
            # Uploading attaches nothing. attach() with what upload returned is the next step: it
            # restarts the account's terminal, and a new chart only observes unless
            # allow_trading is true. This example never calls attach, replace, control or
            # anything else that changes an account.
            try:
                uploaded = client.hosted_eas.upload_files(
                    account,
                    [{"name": compiled["file"], "kind": "expert", "content": program}],
                )
            except PaymentRequired:
                stop(UNPAID)
            print_uploaded(uploaded)
        else:
            print("Not uploaded: run with --upload to send the compiled program for scanning.")


if __name__ == "__main__":
    main()
