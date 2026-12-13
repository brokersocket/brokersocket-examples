# Bot skeleton (Python)

A loop that reads a price, asks a signal what to hold, and trades a demo MT5, MT4 or cTrader account to match. The signal, `decide()`, is a toy breakout: replace it with your own. What's around it is the part to keep.

- **Demo and hedging only, checked before every trade.** It stops before doing anything unless the account's `trade_mode` is `demo` and it is a hedging account, and reads the account again before each trade and before engaging the kill switch: if it stops being demo, or its login or server changes, the bot stops. It also won't trade while the account isn't connected or trading isn't allowed (the kill switch, if asked for, engages anyway).
- **One small position.** It holds at most one position, of the symbol's `volume_min`. On MT5 it leaves `type_filling` out of its orders and closes, and the API picks the mode the symbol allows (or refuses the trade with 422 `filling_unavailable`, nothing sent, where the symbol leaves none to pick). On an MT4 account, which has no filling modes, it leaves it out too; a cTrader symbol lists only `ioc`, which it uses.
- **Its own trades only, unless you ask for more.** Its orders carry magic number `7310`, and while it trades it closes only positions that carry it. A position it opened in an earlier run is picked up again; your other trades are left alone. The exceptions are the two opt-in exit flags below: `--flatten-on-exit` and `--kill-switch-on-exit` close every position and cancel every pending order on the account, yours included.
- **Save, then send, one run at a time.** Each trade's key comes from `brokersocket.new_key()` and is written to `bot-journal.jsonl` before the trade is sent, and its outcome after. A lock file keeps a second run in the same folder from using the journal at the same time. On start it settles what an earlier run left open: a request it has an id for is looked up with `requests.wait`; a trade whose answer never came back stops the bot until you have checked the account.
- **What each close realised.** After a close it prints `realised` from the answer: the profit, commission, swap and fee of the closing deals once its `status` is `known`, or `pending` or `unknown` (no amounts yet, look the request up later).
- **Anything but a plain fill stops it.** A `pending` trade is followed with `requests.wait`, which only looks it up. If a trade then has no outcome, was rejected, was taken without a deal, was a close that filled only in part (a buy that fills in part is held, at the volume that filled), or was settled by hand, or an earlier run left a trade that ended as anything but a full fill, or the client's retries ran out without an answer (`OutcomeUnknown`), the bot stops rather than trade on top of it.
- **Nothing destructive on exit, unless you ask.** On exit (Ctrl+C, `--steps` done, or a stop) it leaves its position as it is, says so, and lists any trade that may still execute.

### Flattening the account on exit

`--flatten-on-exit` closes everything on the account when the bot exits, with one call: `acct.positions.close_all(cancel_pending=True)`. It cancels **every** pending order, then closes **every** position open after that, the bot's and anyone else's, and reads the account again. Unlike the kill switch it doesn't block new orders afterwards.

- **Flat or not.** It prints `flat` from the answer: true only when that last read finds no position and no pending order, and no trade that could add exposure is without a known outcome. So both counts can be 0 while it isn't flat (a buy with no answer yet may still open a position).
- **Sent or not.** Each close and cancellation in `closed` and `cancellations` reached the broker, whatever its state, and each close says what it realised. Those in `failed` and `cancel_failed` never did.
- **Checked like a buy, before each call.** Each close-all, the same key's second one included, is sent only while the account is still the same demo login, connected with trading allowed. Otherwise it says why and sends nothing.
- **The same key retries only what was never sent.** Its key is written to the journal first. If some never reached the broker, it sends the call once more with the same key: that sends only those, never a second close or cancellation, and never touches anything opened since.
- **A new key for new exposure.** If it still isn't flat (a rejected close, or a trade that may still fill), it says so and exits with an error rather than send more. Running it again uses a new key, which reads the account afresh and closes what is open then.
- **Never on top of an earlier trade without an answer.** If an earlier run's trade (a flatten included) has no known outcome, the bot stops at start and doesn't flatten. For a flatten whose answer never came back, it says to check every position, pending order and deal on the account, not only the bot's, and to finish it with the key in the journal and the same body.

It is off by default, and can't be combined with the kill switch.

### The kill switch on exit

`--kill-switch-on-exit` engages the account's [kill switch](https://docs.brokersocket.com/api/kill-switch) when the bot exits, for whatever reason. That is a different thing from closing the bot's own position:

- it closes **every** position and cancels **every** pending order on the account, the bot's and anyone else's (your manual trades and other bots' included);
- it then refuses new orders on the account, from every source, until you lift it in the dashboard or with `acct.kill_switch.lift()`.

Use it when you'd rather have a flat account than a running position nobody watches. It is off by default.

## Run it

```bash
cp .env.example .env   # then put in your key and a demo account's id
uv run --env-file .env bot.py                   # a step every 5 seconds until Ctrl+C
uv run --env-file .env bot.py --interval 1 --steps 60
uv run --env-file .env bot.py --flatten-on-exit
uv run --env-file .env bot.py --kill-switch-on-exit
```

## What you should see

```text
Trading 0.01 EURUSD with magic 7310. Ctrl+C stops.
buy 0.01 EURUSD: req_5f0c2a9e41d7b3a8c6e2f190 completed
close position 881402311: req_7a31c0e95b2d4f8a1c6e3b07 completed
close position 881402311: realised profit 0.12, commission -0.07, swap 0, fee 0 USD
^CStopped. Left as they are: 0 of the bot's positions.
```

With `--flatten-on-exit`, the last lines are:

```text
Flattening the account: every pending order is cancelled and every position closed.
  order 881402350: cancel completed
  position 881402311: close completed, realised profit 0.12, commission -0.07, swap 0, fee 0 USD
Flat: True. Positions left: 0, pending orders left: 0.
```

With `--kill-switch-on-exit`, the last lines are:

```text
Engaging the kill switch: every position and pending order on the account is closed.
Kill switch engaged. Flat: True. Lift it in the dashboard or the API.
```

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
