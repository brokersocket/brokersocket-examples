# Brokersocket examples

[Website](https://brokersocket.com) · [Try the API](https://brokersocket.com/metatrader-rest-api) · [Documentation](https://docs.brokersocket.com/quickstart) · [Free sandbox](https://app.brokersocket.com/register)

Small projects that run as they are, using the [Python](https://github.com/brokersocket/brokersocket-python) and [TypeScript](https://github.com/brokersocket/brokersocket-node) clients for the Brokersocket API: REST access to MetaTrader 5, MetaTrader 4 and cTrader accounts hosted by Brokersocket, their live prices over a WebSocket, the workspace's Trade copiers, webhooks, Rules and Trade journal, Hosted EAs on MT5 and MT4 accounts, the Partner API, and TradingView alerts posted to a hook.

**Use a demo account.** The examples that trade refuse to run unless the account's trade mode is `demo` and it is a hedging account. They are written to be copied into your own code, so they show the parts that keep a real account safe too.

They run as they are on MT5, MT4 and cTrader accounts: the API has the same calls for all three, and the account's `platform` says which it is (`mt5`, `mt4` or `ctrader`).

| Folder | What it shows |
| --- | --- |
| [`python/quickstart`](python/quickstart) | Read the account, place the smallest order the symbol allows, handle every outcome, close what it opened |
| [`python/bot-skeleton`](python/bot-skeleton) | A loop that trades on a signal: keys saved before sending, `requests.wait`, flattening the account or the kill switch on exit (both opt-in) |
| [`python/history-pandas`](python/history-pandas) | Deals into a pandas DataFrame, over a range of the broker's server time |
| [`python/control`](python/control) | The workspace's Trade copiers and webhooks, listed with `copiers.list()` and `webhooks.list()`. It only reads |
| [`python/rules`](python/rules) | An account's Rules listed, their live status and a daily loss rule previewed with `rules.preview()`. It only reads |
| [`python/journal`](python/journal) | A workspace's Trade journal: an account's latest trades, statistics, playbooks and tags with `client.journal`. It only reads |
| [`python/hosted-eas`](python/hosted-eas) | Hosted and eligible accounts listed, status read, and a small EA compiled and downloaded with `client.hosted_eas`; `--upload` also sends it for scanning. It never attaches an EA, changes a chart or trades |
| [`python/partners`](python/partners) | A partner organization's capacity, MT5 and MT4 broker server search, accounts and webhooks with `BrokersocketPartners`. It only reads |
| [`python/price-stream`](python/price-stream) | An account's live prices over a WebSocket with `prices.stream()`, every event printed as it comes. It only reads |
| [`node/quickstart`](node/quickstart) | The quickstart in TypeScript |
| [`node/worker`](node/worker) | A Cloudflare Worker that reads an account on a schedule and logs a report |
| [`node/control`](node/control) | The copier and webhook listing in TypeScript |
| [`node/rules`](node/rules) | The rules listing, status and preview in TypeScript |
| [`node/journal`](node/journal) | The trade journal listing, statistics, playbooks and tags in TypeScript |
| [`node/hosted-eas`](node/hosted-eas) | The hosted EA listing, status, compilation and download in TypeScript |
| [`node/partners`](node/partners) | The partner capacity, broker server search, accounts and webhook listing in TypeScript. It only reads |
| [`node/price-stream`](node/price-stream) | The live price stream in TypeScript |
| [`tradingview`](tradingview) | Alert message templates, and a dry run posted to your own hook (`"test": true`). Hooks trade MT5, MT4 and cTrader accounts |

Each folder has its own README, an `.env.example` and pinned dependencies. Copy `.env.example` to `.env` and fill it in: your workspace's key from the dashboard's **API key** page (`bsk_...`) and the account's id (`acc_...`) from the same page. The `control` examples need only the key, as copiers and webhooks belong to the workspace. The `hosted-eas` examples also need only the key, unless `--upload` is given, which needs an MT5 account's id. The `partners` examples need only a partner provisioning key (`bsp_...`) from the Partner Hub, not a workspace key. In `tradingview/` it takes your hook's URL instead: a hook's URL is its credential, and the dry run doesn't use the API key.

## What every trading example does

These are the habits worth copying from them:

- **Volume comes from the symbol, and so does the filling mode.** The volume is the symbol's `volume_min`: the trade server rejects one outside its minimum and step. On MT5 the examples leave `type_filling` out of orders and closes, and the API picks the mode the symbol allows (`fok`, else `ioc`, else what its execution takes), saying which in the answer's `sent.type_filling`. Where the symbol leaves no mode to pick, the API refuses the trade with 422 `filling_unavailable` and sends nothing. On MT4, which has no filling modes (a symbol's `filling_modes` is empty), they leave it out too. A cTrader symbol lists only `ioc`, so that is the one they use there.
- **`completed` doesn't mean filled.** A pending order placed, a change and a cancel can all be `completed`. A fill has a deal: `result.deal` isn't 0.
- **A key is saved before the trade is sent.** Each trade gets a new key from `new_key()` (Python) or `newKey()` (TypeScript), written to a journal file first. If an answer is lost, the next run finds the open entry and won't trade on top of it.
- **A pending trade is followed with `requests.wait`**, which only looks the request up and never sends it again.
- **A magic number marks the example's own trades.** While trading it closes only positions that carry it (the bot's opt-in exit flags, below, are the exception), and reads the positions again after a close, as a close can fill only in part. What is left keeps its `identifier` (on MT4 it gets a new `ticket`).
- **What a close realised is read from its answer, not assumed.** A close's `realised` totals the profit, commission, swap and fee of its closing deals once its `status` is `known`. While it is `pending` (the broker hasn't reported every deal yet) or `unknown` (the deals can't be told apart yet) it has no amounts, never 0 in their place: look the request up later.
- **Nothing beyond the example's own trades is touched unless you ask.** Flattening the account on exit (`close_all` with `cancel_pending`) and the kill switch close everything on the account, so the bot does either only with a flag.
- **History ranges are the broker's server time**, built from the account's `server_time`, never from your clock or UTC (on a cTrader account the server time is UTC).

## How they are tested

Every example runs end to end in CI against a local mock of the API ([`tests/mock_brokersocket.py`](tests/mock_brokersocket.py)), with no key and no account, on the SDK versions pinned here. The mock checks the shape of every request and answer against the API's published OpenAPI document (how the API behaves, it models from the docs), and the tests check what each example sent, on MT5, MT4 and cTrader accounts: demo accounts only, the minimum volume, a filling mode the symbol allows (or none on MT5, where the API picks it), the magic number, a saved key, and nothing touched that the example didn't open unless it was asked to flatten the account. The `control` examples are checked to make one read of each list and nothing else, with Masters and Followers on all three platforms, and never to print a webhook's URL or secret hint. The `rules` examples are checked to list, read status and preview with one call each and an account filter, and to change nothing. The `journal` examples are checked to list the latest trades, read statistics, list playbooks and list tags with one call each, with the account filter where it applies, and to change nothing; money across currencies and a missing R print as not known. The `hosted-eas` examples are checked to list the hosted and eligible accounts, read each hosted account's status, compile and download a small EA, upload a program for scanning only with `--upload`, make no change to an EA, chart or trade, never send the API key to the compile or upload services and never print a grant or link. The `partners` examples are checked to read capacity, search the MT5 and MT4 servers, list accounts and list webhooks with one call each, change nothing, print the same text in both languages, and never print the key, a webhook's URL or its secret hint; the Partner API isn't in the OpenAPI document, so its mock answers follow the SDK's types instead. The `price-stream` examples run against a real WebSocket in the mock: they are checked to open one stream with the key in its header and only `symbols` in its query, print every kind of event, send nothing on it and make no other call, close it cleanly on Ctrl+C, keep streaming the same symbols after it drops, and stop for good on a refused or rolled key or a removed account, never printing the key. The examples read `BROKERSOCKET_BASE_URL`, and the `partners` examples `BROKERSOCKET_PARTNER_BASE_URL`, only so the tests can point them at the mock; leave both unset.

A scheduled job runs them again every day on the newest published SDKs and opens an issue if they break.

```bash
uv sync
for project in node/*/; do (cd "$project" && npm ci); done
uv run pytest
```

## Links

- Docs: [Quickstart](https://docs.brokersocket.com/quickstart), [API reference](https://docs.brokersocket.com/api/place-an-order), [Errors and retcodes](https://docs.brokersocket.com/errors), [MT4 accounts](https://docs.brokersocket.com/mt4), [cTrader accounts](https://docs.brokersocket.com/ctrader), [Trade copier](https://docs.brokersocket.com/trade-copier), [Webhooks](https://docs.brokersocket.com/webhooks), [Rules](https://docs.brokersocket.com/rules), [Trade journal](https://docs.brokersocket.com/journal), [Hosted EAs](https://docs.brokersocket.com/hosted-eas), [Partner API](https://docs.brokersocket.com/partners), [TradingView alerts](https://docs.brokersocket.com/tradingview)
- SDKs: [brokersocket on PyPI](https://pypi.org/project/brokersocket/) ([source](https://github.com/brokersocket/brokersocket-python)), [brokersocket on npm](https://www.npmjs.com/package/brokersocket) ([source](https://github.com/brokersocket/brokersocket-node))
- Questions about your account or billing: [support@brokersocket.com](mailto:support@brokersocket.com). Problems with an example: [issues](https://github.com/brokersocket/brokersocket-examples/issues).

## Licence

MIT. See [LICENSE](LICENSE).

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
