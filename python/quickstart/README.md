# Quickstart (Python)

Reads a demo account, buys the smallest volume the symbol allows, handles the outcome, and closes the position it opened. It runs on MT5, MT4 and cTrader accounts.

- It stops unless the account's `trade_mode` is `demo`, it is a hedging account, it is connected and trading is allowed. (On a netting account one position holds every trade's volume on a symbol, so "the position this script opened" can include other trades.)
- It takes the volume (`volume_min`) from the symbol. On MT5 it leaves `type_filling` out of the order and the close: the API picks the mode the symbol allows and says which in `sent["type_filling"]`, or refuses the trade with 422 `filling_unavailable` (nothing sent) where the symbol leaves none to pick. On an MT4 account (`platform` is `mt4`), which has no filling modes, it leaves it out too; a cTrader symbol lists only `ioc`, which it uses. Where the symbol executes on request or instantly, it sends the current price with a deviation.
- Its orders carry magic number `4021`, and it only closes the position its own order opened. It won't buy while a position or pending order with that number is still on the account from an earlier run: close it first.
- Each trade's idempotency key is written to `quickstart-journal.jsonl` before the trade is sent, and its outcome once known. A `pending` answer is followed with `requests.wait`. If the answer to a trade is lost, the entry stays open, and the next run stops until you have checked the account.
- It reads the account again before each trade, and stops if it is no longer demo, connected with trading allowed, or on the same login and server. One run at a time uses the journal in a folder (`quickstart-journal.lock`, the same lock the TypeScript quickstart uses; delete it only if a run was killed outright and no run is going).
- `completed` is not taken to mean filled: it looks for a deal in the result. After closing, it reads the positions again by `identifier`: a close can fill only in part, and then it says how much is left (on MT4 what is left has a new ticket).
- It says what the close realised (`closed.realised`): the profit, commission, swap and fee of its closing deals once its `status` is `known`. While it is `pending` or `unknown` there are no amounts yet, and it says to look the request up later.
- Ctrl+C while a trade has no outcome yet says which trade may still execute.

## Run it

You need [uv](https://docs.astral.sh/uv/) (or Python 3.10 or later and `pip install brokersocket==0.6.1`).

```bash
cp .env.example .env   # then put in your key and a demo account's id
uv run --env-file .env quickstart.py
```

`BROKERSOCKET_SYMBOL` is the symbol exactly as your broker names it (`EURUSD` on one broker can be `EURUSD.r` on another).

## What you should see

```text
Account 5058427372 on ExampleBroker-Demo: connected, balance 10000 USD
Filled: deal 771203455, 0.01 at 1.08412 (filling ioc)
Closed position 881402311: deal 771203498 (filling ioc)
Realised: profit 0.12, commission -0.07, swap 0, fee 0 USD
```

`(filling ioc)` is the mode the API picked from the symbol, shown on MT5 accounts. If the broker hasn't reported the closing deal yet, the last line says `Realised: pending` instead, with the request to look up later. With the market closed you would see `Not filled: rejected TRADE_RETCODE_MARKET_CLOSED ...`, and nothing is closed. Run it on an account that isn't demo and it stops before sending anything:

```text
This account's trade mode is 'real'. The quickstart trades only on demo accounts.
```

See the [quickstart](https://docs.brokersocket.com/quickstart) and [errors and retcodes](https://docs.brokersocket.com/errors) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
