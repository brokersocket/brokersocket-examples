# Rules (TypeScript)

Lists an account's [trading rules](https://docs.brokersocket.com/rules), their live status and a preview of a new rule with `client.rules.list()`, `client.rules.status()` and `client.rules.preview()`. The same script as [`python/rules`](../../python/rules). It changes nothing: it never creates, changes, deletes or lifts a rule or a lock.

- `listRules()` returns the account's rules whole as a `RuleList` (`{ rules: [...] }`), oldest first, with each rule's status, whether it is a dry run (`monitor_only`) and its summary in words.
- `ruleStatus()` returns a `RuleStatusList` (`{ accounts: [...] }`) with whether the host answered, the terminal connection, the kill switch and its locks, each rule's state and its meters. When the host did not answer, the figures are shown as not known.
- `previewRule()` checks a 4% daily loss rule without saving it. A preview stores nothing; `client.rules.create` with the same fields and `"monitor_only": true` would save it as a dry run, and a live account rule closes positions and locks the account at its limit.

## Run it

Node 22.18 or later (it runs the TypeScript file directly).

```bash
npm install
cp .env.example .env   # then put in your workspace's key and an account's id
npm start
```

## What you should see

```text
Rules: 2
  rl_01kc3m9qf2v8s5t6x4b0c1d2e7 "Auto breakeven": active, dry run: no
    At $500 profit, Move the stop 1 pip past entry. Then trail by 15 pips in steps of 5.
  rl_01kc3m9qf3a1b2c3d4e5f6g7h8 "Daily loss limit": active, dry run: no
    At a daily loss of 4% from the higher of day-start balance and equity, Close all trades, cancel pending orders and lock the account until the next reset at 17:00.

Status for acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f (ExampleBroker-Demo · 5058427372):
  Host answered: yes
  Terminal connected: yes
  Balance 10000 USD, equity 10000 USD
  Kill switch: off
  Rule states: 2
    rl_01kc3m9qf2v8s5t6x4b0c1d2e7: watching
    rl_01kc3m9qf3a1b2c3d4e5f6g7h8: watching
      daily_loss: 0 of 400 USD used

Preview (nothing is saved):
  Sentence: At a daily loss of 4% from the higher of day-start balance and equity, Close all trades, cancel pending orders and lock the account until the next reset at 17:00.
  Warnings: none
  Errors: none
```

See the [Rules guide](https://docs.brokersocket.com/rules) and the [Rules API](https://docs.brokersocket.com/api/rules-api) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
