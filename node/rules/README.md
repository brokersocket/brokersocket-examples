# Rules (TypeScript)

Lists an account's [trading rules](https://docs.brokersocket.com/rules), their live status and a preview of a new rule with `client.rules.list()`, `client.rules.status()` and `client.rules.preview()`. The same script as [`python/rules`](../../python/rules). It changes nothing: it never creates, changes, deletes or lifts a rule or a lock.

- `listRules()` returns the account's rules whole, a `RuleList` (`{ rules: [...] }`), oldest first, with each rule's status, whether it is a dry run (`monitor_only`) and its summary in words.
- `ruleStatus()` returns a `RuleStatusList` (`{ accounts: [...] }`). For the account it says whether its host answered, whether the terminal is connected, whether the kill switch is engaged and what holds it (each lock's message), then each rule's live state and its meters. When the host did not answer, the figures are not known and it never prints a null figure as 0.
- `previewRule()` checks a daily loss account rule (4 percent of the day's starting balance or equity, whichever is higher, closes positions and locks the account, resets at 17:00 in New York, warns at 80 percent) without saving it. A preview stores nothing. `client.rules.create` with the same fields and `monitor_only: true` would save it as a dry run, which records what it would do and changes nothing. A live account rule closes positions and locks the account when its limit is reached.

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
      daily_loss: 250 of 4040 USD used

Preview (nothing is saved):
  Sentence: At a daily loss of 4% from the higher of day-start balance and equity, Close all trades, cancel pending orders and lock the account until the next reset at 17:00.
  Warnings: none
  Errors: none
```

See the [Rules guide](https://docs.brokersocket.com/rules) and the [Rules API](https://docs.brokersocket.com/api/rules-api) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
