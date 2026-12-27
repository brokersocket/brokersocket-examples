"""A workspace's trade journal, read with the API key. It only reads.

`trades()`, `stats()`, `playbooks()` and `tags()` return the API's answers whole, as the SDK's
types from `brokersocket.types`, to use in your own code.
"""

from __future__ import annotations

import os

from brokersocket import Brokersocket
from brokersocket.types import (
    JournalPlaybookList,
    JournalStats,
    JournalTagList,
    JournalTotals,
    JournalTradePage,
)

ACCOUNT = os.environ["BROKERSOCKET_ACCOUNT"]


def list_trades(client: Brokersocket, account: str) -> JournalTradePage:
    """The latest trades on one account."""
    return client.journal.trades(account=account, per_page=10)


def trade_stats(client: Brokersocket, account: str) -> JournalStats:
    """The statistics of the account's closed trades."""
    return client.journal.stats(account=account)


def list_playbooks(client: Brokersocket) -> JournalPlaybookList:
    """Every playbook, with its checklist and figures."""
    return client.journal.playbooks()


def list_tags(client: Brokersocket) -> JournalTagList:
    """Every tag of the workspace."""
    return client.journal.tags()


def money(value: float | None, currency: str | None) -> str:
    if value is None:
        return "not known"
    if currency is None:
        return f"{value:.2f}"
    return f"{value:.2f} {currency}"


def percent(fraction: float | None) -> str:
    if fraction is None:
        return "not known"
    return f"{fraction * 100:.1f}%"


def ratio(value: float | None) -> str:
    if value is None:
        return "not known"
    return f"{value:.2f}"


def totals_text(totals: JournalTotals) -> str:
    return (
        f"{totals['trades']} closed, win rate {percent(totals['win_rate'])}, "
        f"net {money(totals['net'], totals['currency'])}, "
        f"profit factor {ratio(totals['profit_factor'])}, average R {ratio(totals['avg_r'])}"
    )


def print_trades(page: JournalTradePage) -> None:
    print(f"Trades: {page['total']}")
    for trade in page["trades"]:
        review = "reviewed" if trade["reviewed"] else "not reviewed"
        print(
            f"  {trade['id']} {trade['symbol']} {trade['side']} {trade['volume']:.2f} lots, "
            f"net {money(trade['net'], trade['currency'])}, R {ratio(trade['r'])}, {review}"
        )


def print_stats(stats: JournalStats) -> None:
    totals = stats["totals"]
    print("Stats:")
    print(f"  Closed trades: {totals['trades']}")
    print(f"  Win rate: {percent(totals['win_rate'])}")
    print(f"  Net: {money(totals['net'], totals['currency'])}")
    print(f"  Profit factor: {ratio(totals['profit_factor'])}")
    print(f"  Average R: {ratio(totals['avg_r'])}")
    print(f"  Total R: {ratio(totals['total_r'])}")


def print_playbooks(books: JournalPlaybookList) -> None:
    print(f"Playbooks: {len(books['playbooks'])}")
    for book in books["playbooks"]:
        print(f'  {book["id"]} "{book["name"]}"')
        print(f"    Checklist: {len(book['checks'])}")
        for check in book["checks"]:
            print(f"      - {check['label']}")
        print(f"    All trades: {totals_text(book['totals'])}")
        print(f"    Followed every check: {totals_text(book['followed'])}")
        print(f"    Broke a check: {totals_text(book['broken'])}")


def print_tags(tags: JournalTagList) -> None:
    print(f"Tags: {len(tags['tags'])}")
    for tag in tags["tags"]:
        print(f"  {tag['id']} {tag['name']} ({tag['kind']})")


def main() -> None:
    # Reads the API key env. BROKERSOCKET_BASE_URL is only for tests against a local mock.
    with Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL")) as client:
        trades = list_trades(client, ACCOUNT)
        stats = trade_stats(client, ACCOUNT)
        playbooks = list_playbooks(client)
        tags = list_tags(client)
    # update_trade() and update_day() write reviews and notes, never anything at the broker.
    # This example doesn't call them.
    print_trades(trades)
    print()
    print_stats(stats)
    print()
    print_playbooks(playbooks)
    print()
    print_tags(tags)


if __name__ == "__main__":
    main()
