# Brokersocket examples

Small projects that run as they are, using the [Python](https://github.com/brokersocket/brokersocket-python) and [TypeScript](https://github.com/brokersocket/brokersocket-node) clients for the Brokersocket API: REST access to MetaTrader 5 and MetaTrader 4 accounts hosted by Brokersocket, plus TradingView alerts posted to a hook (MT5 accounts only for now).

**Use a demo account.** The examples that trade refuse to run unless the account's trade mode is `demo` and it is a hedging account. They are written to be copied into your own code, so they show the parts that keep a real account safe too.

They run as they are on MT5 and MT4 accounts: the API has the same calls for both, and the account's `platform` says which it is (`mt5` or `mt4`).

| Folder | What it shows |
| --- | --- |
| [`python/quickstart`](python/quickstart) | Read the account, place the smallest order the symbol allows, handle every outcome, close what it opened |
| [`python/bot-skeleton`](python/bot-skeleton) | A loop that trades on a signal: keys saved before sending, `requests.wait`, the kill switch on exit (opt-in) |
| [`python/history-pandas`](python/history-pandas) | Deals into a pandas DataFrame, over a range of the broker's server time |
| [`node/quickstart`](node/quickstart) | The quickstart in TypeScript |
| [`node/worker`](node/worker) | A Cloudflare Worker that reads an account on a schedule and logs a report |
| [`tradingview`](tradingview) | Alert message templates, and a dry run posted to your own hook (`"test": true`). Hooks trade MT5 accounts for now |

Each folder has its own README, an `.env.example` and pinned dependencies. Copy `.env.example` to `.env` and fill it in: your workspace's key from the dashboard's **API key** page (`bsk_...`) and the account's id (`acc_...`) from the same page. In `tradingview/` it takes your hook's URL instead: a hook's URL is its credential, and the dry run doesn't use the API key.

## What every trading example does

These are the habits worth copying from them:

- **Filling mode and volume come from the symbol.** A symbol allows only some filling modes and volumes, and MT5 rejects an order with any other. A market order uses `fok` or `ioc`, whichever the symbol lists; if it lists neither, the example stops and says so. On MT4, which has no filling modes (a symbol's `filling_modes` is empty), the examples send `fok`, which MT4 ignores. The volume is the symbol's `volume_min`.
- **`completed` doesn't mean filled.** A pending order placed, a change and a cancel can all be `completed`. A fill has a deal: `result.deal` isn't 0.
- **A key is saved before the trade is sent.** Each trade gets a new key from `new_key()` (Python) or `newKey()` (TypeScript), written to a journal file first. If an answer is lost, the next run finds the open entry and won't trade on top of it.
- **A pending trade is followed with `requests.wait`**, which only looks the request up and never sends it again.
- **A magic number marks the example's own trades.** It only ever closes positions that carry it, and reads the positions again after a close, as a close can fill only in part. What is left keeps its `identifier` (on MT4 it gets a new `ticket`).
- **History ranges are the broker's server time**, built from the account's `server_time`, never from your clock or UTC.

## How they are tested

Every example runs end to end in CI against a local mock of the API ([`tests/mock_brokersocket.py`](tests/mock_brokersocket.py)), with no key and no account, on the SDK versions pinned here. The mock checks the shape of every request and answer against the API's published OpenAPI document (how the API behaves, it models from the docs), and the tests check what each example sent, on an MT5 account and an MT4 one: demo accounts only, the minimum volume, a filling mode the symbol allows, the magic number, a saved key, and nothing touched that the example didn't open. The examples read `BROKERSOCKET_BASE_URL` only so the tests can point them at the mock; leave it unset.

A scheduled job runs them again every day on the newest published SDKs and opens an issue if they break.

```bash
uv sync
(cd node/quickstart && npm ci); (cd node/worker && npm ci)
uv run pytest
```

## Links

- Docs: [Quickstart](https://docs.brokersocket.com/quickstart), [API reference](https://docs.brokersocket.com/api/place-an-order), [Errors and retcodes](https://docs.brokersocket.com/errors), [TradingView alerts](https://docs.brokersocket.com/tradingview)
- SDKs: [brokersocket on PyPI](https://pypi.org/project/brokersocket/) ([source](https://github.com/brokersocket/brokersocket-python)), [brokersocket on npm](https://www.npmjs.com/package/brokersocket) ([source](https://github.com/brokersocket/brokersocket-node))
- Questions about your account or billing: [support@brokersocket.com](mailto:support@brokersocket.com). Problems with an example: [issues](https://github.com/brokersocket/brokersocket-examples/issues).

## Licence

MIT. See [LICENSE](LICENSE).

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
