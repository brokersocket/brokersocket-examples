"""Stream an account's live prices over a WebSocket and print each event. It only reads.

The stream pushes a symbol's bid and ask as the broker sends them, so there is nothing to poll.
The SDK reconnects on its own when the stream drops, and asks again for the same symbols, so a
second `connected` event means it reconnected. It stops for good when the key is refused, rolled
or revoked (AuthenticationError) or the account is gone (NotFound). Ctrl+C closes the stream.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

from brokersocket import AuthenticationError, Brokersocket, BrokersocketError, NotFound

ACCOUNT = os.environ["BROKERSOCKET_ACCOUNT"]
# Up to 50 symbols, comma separated, exactly as your broker names them.
SYMBOLS = [name.strip() for name in os.environ.get("BROKERSOCKET_SYMBOLS", "EURUSD").split(",")]


def server_clock(time_msc: int) -> str:
    """A tick's time on the broker's server clock: UTC on cTrader, the broker's own time zone
    on MT5 and MT4."""
    seconds, milliseconds = divmod(time_msc, 1000)
    return f"{datetime.fromtimestamp(seconds, timezone.utc):%H:%M:%S}.{milliseconds:03d}"


def watching(symbols: list[str], pending: list[str], unknown: list[str]) -> str:
    """What the stream watches now, from a `connected` or `subscribed` event."""
    text = f"Watching {', '.join(symbols) or 'nothing'}"
    if pending:
        text += f", waiting for the broker to confirm {', '.join(pending)}"
    if unknown:
        text += f". Not at this broker: {', '.join(unknown)} (check the account's symbol list)"
    return text


def main() -> None:
    # Reads the API key env. BROKERSOCKET_BASE_URL is only for tests against a local mock.
    with (
        Brokersocket(base_url=os.environ.get("BROKERSOCKET_BASE_URL")) as client,
        client.account(ACCOUNT).prices.stream(SYMBOLS) as stream,
    ):
        for event in stream:
            if event["type"] == "tick":
                print(
                    f"{event['symbol']} bid {event['bid']} ask {event['ask']} "
                    f"at {server_clock(event['time_msc'])} server time"
                )
            elif event["type"] == "connected":
                broker = "connected" if event["connected"] else "away"
                print(f"Stream open on {event['account']}, broker {broker}")
                print(watching(event["subscribed"], event["pending"], event["unknown"]))
            elif event["type"] == "subscribed":
                print(watching(event["symbols"], event["pending"], event["unknown"]))
            elif event["type"] == "status":
                if event["connected"]:
                    print("Broker connected")
                else:
                    # Ticks stop while the account reconnects to its broker. The stream stays open.
                    reason = event.get("reason", "no reason given")
                    print(f"Broker away ({reason}): no ticks until it reconnects")
            elif event["type"] == "error":
                print(f"Refused {event['code']}: {event['message']}")
    print("The stream closed.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("The stream closed.")  # leaving the `with` closed it
    except AuthenticationError as error:
        sys.exit(f"The API key was refused, or rolled or revoked while streaming: {error}")
    except NotFound as error:
        sys.exit(f"No such account, or it was removed from the workspace: {error}")
    except BrokersocketError as error:
        sys.exit(f"The stream stopped: {error}")
