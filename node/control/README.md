# Copiers and webhooks (TypeScript)

Lists your workspace's [Trade copiers](https://docs.brokersocket.com/trade-copier) and [webhooks](https://docs.brokersocket.com/webhooks) with `client.copiers.list()` and `client.webhooks.list()`. The same script as [`python/control`](../../python/control). It only reads: it never makes, changes, pauses or deletes anything, and never touches a kill switch.

- Copiers and webhooks belong to the workspace, so it needs only the API key, no account id.
- `listCopiers()` and `listWebhooks()` return the answers whole, a `CopierList` (`{ copiers: [...] }`) and a `WebhookList` (`{ webhooks: [...] }`), to use in your own code. The sandbox copier comes last, and webhooks come oldest first.
- A copier's Master and Followers can be MT5, MT4 or cTrader accounts, in any mix: each account's `platform` says which (`mt5`, `mt4` or `ctrader`).
- The `enabled` or `disabled` after a Follower is only its own `enabled` setting, not whether it is copying. An enabled Follower copies nothing while the copier is paused or blocked or its kill switch is engaged, so read it together with the copier's `status` and kill switch.
- What it prints leaves out each webhook's `url` and `secret_hint`. The signing secret itself is never in an answer, and a receiver's URL can carry a token of its own, so keep it out of logs.

## Run it

Node 22.18 or later (it runs the TypeScript file directly).

```bash
npm install
cp .env.example .env   # then put in your workspace's key
npm start
```

## What you should see

```text
Copiers: 1
  cp_01kc2m4x7r9t3v5w8y0z2b4d6f "London to New York": active
    Kill switch off, revision 7 applied
    Master    mt5 5058427372 on ExampleBroker-Demo (London)
    Follower  mt4 2100458113 on ExampleBroker-Live (New York), enabled
    Follower  ctrader 4419302 on IC Markets-Demo (London), disabled
    Symbols: 6 confirmed, 1 to check, 0 unmapped
    Last 24 h: 14 copied, 1 skipped

Webhooks: 1
  wh_01kc2m9q3s5u7w9y1a3c5e7g9j "Fills to our server": active, every account
    Events: deal.created, request.*
    Last 24 h: 31 delivered, 0 failed
    Failed in a row: 0
```

See the copier's [API](https://docs.brokersocket.com/trade-copier#api) and the webhooks' [API](https://docs.brokersocket.com/webhooks#api) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
