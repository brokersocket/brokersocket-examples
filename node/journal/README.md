# Trade journal (TypeScript)

Reads a workspace's [Trade journal](https://docs.brokersocket.com/journal) with `client.journal.trades()`, `client.journal.stats()`, `client.journal.playbooks()` and `client.journal.tags()`. The same script as [`python/journal`](../../python/journal). It only reads: `updateTrade()` and `updateDay()` write reviews and notes, never anything at the broker, and this example doesn't call them.

- `listTrades()` returns the account's latest trades as a `JournalTradePage`, with each trade's id, symbol, side, volume, net result, R and review state. R is not known when the trade has no risk set.
- `tradeStats()` returns a `JournalStats` with closed trades, win rate, net, profit factor, average R and total R. Money is not known across several currencies, and ratios can be not known too.
- `listPlaybooks()` returns a `JournalPlaybookList` with each playbook's checklist and its figures for all trades, trades that followed every check, and trades that broke a check.
- `listTags()` returns a `JournalTagList` with each tag's id, name and kind.

Win rates are fractions of 1 in the API and are printed as percentages.

## Run it

Node 22.18 or later (it runs the TypeScript file directly).

```bash
npm install
cp .env.example .env   # then put in your workspace's key and an account's id
npm start
```

## What you should see

```text
Trades: 4
  jt_01kc3m9qp3a2b3c4d5e6f7a8b9 EURUSD long 0.10 lots, net -0.35 USD, R -0.02, not reviewed
  jt_01kc3m9qp1a2b3c4d5e6f7a8b9 XAUUSD long 0.10 lots, net 71.80 USD, R 2.39, reviewed
  jt_01kc3m9qp2a2b3c4d5e6f7a8b9 EURUSD short 0.10 lots, net -21.70 USD, R -1.08, not reviewed
  jt_01kc3m9qp4a2b3c4d5e6f7a8b9 EURUSD long 0.10 lots, net 29.30 USD, R not known, not reviewed

Stats:
  Closed trades: 3
  Win rate: 66.7%
  Net: 79.40 USD
  Profit factor: 4.66
  Average R: 0.65
  Total R: 1.31

Playbooks: 1
  pb_01kc3m9qk1a2b3c4d5e6f7a8b9 "London sweep"
    Checklist: 2
      - London low swept
      - News clear for 30 minutes
    All trades: 1 closed, win rate 100.0%, net 71.80 USD, profit factor not known, average R 2.39
    Followed every check: 1 closed, win rate 100.0%, net 71.80 USD, profit factor not known, average R 2.39
    Broke a check: 0 closed, win rate not known, net 0.00, profit factor not known, average R not known

Tags: 3
  tg_01kc3m9qh1a2b3c4d5e6f7a8b9 Moved SL (mistake)
  tg_01kc3m9qh3a2b3c4d5e6f7a8b9 News day (custom)
  tg_01kc3m9qh2a2b3c4d5e6f7a8b9 Trending (condition)
```

See the [Trade journal guide](https://docs.brokersocket.com/journal) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
