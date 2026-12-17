# Live prices (TypeScript)

Streams an account's live prices over a WebSocket with `client.account(id).prices.stream([...])` and prints each event as it comes, so there is nothing to poll. The same script as [`python/price-stream`](../../python/price-stream). It only reads: the stream carries prices and the account's connection to its broker, never trades, and the script sends no changes on it. It works on MT5, MT4 and cTrader accounts and on the sandbox.

- Each event is told apart by `type`, and TypeScript narrows it on `event.type`:
  - `tick`: a symbol's new `bid` and `ask`, with the tick call's other fields. `time_msc` is by the broker's server clock: UTC on cTrader, and on MT5 and MT4 whatever time zone the broker runs its server in, not necessarily yours. A symbol gets at most one tick every 50 ms (the latest price, skipping those in between), so don't count on seeing every tick the broker sends.
  - `connected`: first on every stream. What it watches (`subscribed`), the names the broker hasn't confirmed yet (`pending`, while the account is away from its broker) and the names it doesn't have (`unknown`, not watched: check the spelling in the account's symbol list).
  - `subscribed`: the stream's whole set after a change, and unasked once pending names are confirmed.
  - `status`: the account's connection to its broker changed. Ticks stop while it is away, and the stream stays open.
  - `error`: a change was refused, and the stream stays open. Check `code`, not `message`.
- The SDK reconnects on its own when the stream drops, with backoff, and asks again for the same symbols: a second `connected` event means it reconnected. It stops for good, throwing, when the key is refused, rolled or revoked (`AuthenticationError`) or the account is deleted or removed from the workspace (`NotFound`).
- Ctrl+C calls `stream.close()`, which ends the `for await` loop, and the script says so.
- To change what an open stream watches, call `stream.subscribe(["GBPUSD"])`, `stream.unsubscribe(["GBPUSD"])` or `stream.set(["XAUUSD"])`, each answered with a `subscribed` event. `set([])` stops watching everything and keeps the stream open.
- The key goes in the header of the request that opens the stream, so it runs from a server, a bot or a script, not a web page. An account takes up to 5 streams and 50 symbols across them.

## Run it

Node 22.18 or later (it runs the TypeScript file directly).

```bash
npm install
cp .env.example .env   # then put in your key, an account's id and the symbols to watch
npm start
```

## What you should see

```text
Stream open on acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f, broker connected
Watching EURUSD, XAUUSD
EURUSD bid 1.08512 ask 1.08524 at 16:10:25.114 server time
XAUUSD bid 2391.42 ask 2391.71 at 16:10:25.180 server time
EURUSD bid 1.08514 ask 1.08526 at 16:10:25.233 server time
The stream closed.
```

See [Price streaming](https://docs.brokersocket.com/price-streaming) in the docs for the stream's messages, close codes and limits.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
