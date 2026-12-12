# TradingView alerts

Message templates for a Brokersocket hook, and a script that posts one to your own hook as a **dry run**.

A hook is a webhook URL that trades: you create it in the dashboard, point it at your MT5, MT4 or cTrader accounts, and paste its URL and a message into a TradingView alert. See [TradingView alerts](https://docs.brokersocket.com/tradingview), [alert messages](https://docs.brokersocket.com/tradingview-messages) and [alert outcomes](https://docs.brokersocket.com/tradingview-outcomes).

## The templates

Paste one into the **Message** box of a TradingView alert. TradingView fills in the `{{...}}` placeholders when the alert fires (in an alert's message box, not inside a script's `alert()` call).

| Template | For |
| --- | --- |
| [`open-buy.json`](templates/open-buy.json) | An indicator's `alertcondition()`: buy, sized to risk 1% of the account at a 25 pip stop loss |
| [`close-buy.json`](templates/close-buy.json) | The matching exit: closes the buys this template's lane holds |
| [`open-buy-limit.json`](templates/open-buy-limit.json) | A buy limit 15 pips below the price, for the day, at a fixed 0.01 lots. MT5 only as it is: MT4 and cTrader have no `day` expiry, so change `expires` to `gtc` for them |
| [`strategy.json`](templates/strategy.json) | A strategy's order fills: strategy mode, which brings the account's position to the strategy's |
| [`strategy-every-tick.json`](templates/strategy-every-tick.json) | The same, for a strategy that can fill more than once in a bar (see below) |
| [`close-all.json`](templates/close-all.json) | Cancels the pending orders and closes the positions of every lane tagged `ema` |

Each has a `tag` (its lane: a hook only acts on positions its own lane opened) and an `event_id` built from the template's `src`, the symbol, the interval and the bar's time, so an alert TradingView sends twice is recognised and never trades twice. Change `src` when you copy a template for a new alert. The dashboard's message builder writes these for you, too.

### How often an alert may fire

Those `event_id`s assume **at most one alert per bar for each action**: a second alert with the same id in the same bar is refused as a `duplicate` (or a `conflict`, if its message differs), so a legitimate second exit in one bar would be dropped. So:

- **Indicator templates** (`open-buy.json`, `close-buy.json`, `open-buy-limit.json`, `close-all.json`): create the alert with the frequency **Once per bar close**.
- **`strategy.json`**: for a strategy that fills at most once per bar for each order id and position. A strategy evaluated on every tick (`calc_on_every_tick = true`) can fill more than once in a bar.
- **`strategy-every-tick.json`**: adds `{{strategy.order.alert_message}}` to the `event_id`. The strategy passes a counter there that goes up with each order it places, so every fill gets its own id. In Pine, `varip int orders = 0`, then for each order `orders += 1` and `strategy.entry("Long", strategy.long, alert_message = str.tostring(orders))`. The docs' [order fills](https://docs.brokersocket.com/tradingview#order-fills-strategies) section has the whole script.

See [ids, duplicates and order](https://docs.brokersocket.com/tradingview-messages#ids-duplicates-and-order).

## The dry run

`dry_run.py` fills in the placeholders with sample values, adds `"test": true`, and posts the message to your hook, as TradingView would. With `"test": true`, Brokersocket checks the message against each account the hook targets as it is now (the symbol map, sizing, levels, and the margin check; on MT4, the account's free margin) and **trades nothing**. The answer only says whether the alert was recorded; what the dry run found is in the hook's alert log in the dashboard.

The hook's URL is its credential: anyone who has it can send alerts to your accounts. Keep it in `.env` (it's in `.gitignore`), and the script never prints its secret.

It needs Python 3.10 or later and nothing else.

```bash
cp .env.example .env     # then put in your hook's URL
set -a; . ./.env; set +a
python dry_run.py templates/open-buy.json --symbol OANDA:EURUSD --interval 60
```

## What you should see

```text
Posting a dry run to https://hooks.brokersocket.com/t/hk_.../whk_...:
{
  "action": "open",
  "src": "q7m2",
  "event_id": "q7m2-ema-OANDA:EURUSD-60-open-buy-2026-11-08T14:30:00Z",
  ...
  "test": true
}
200: Recorded. The dry run's result is in the hook's alert log in the dashboard.
```

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
