# Partner API (TypeScript)

Reads a partner organization's capacity, broker servers, accounts and webhooks with `BrokersocketPartners`, the [Partner API](https://docs.brokersocket.com/partners) client. The same script as [`python/partners`](../../python/partners). It only reads: it never connects, changes or deletes an account or a webhook, and never trades.

- The Partner API is for companies that connect their own users' MT5 and MT4 accounts. Access is by application at [partners.brokersocket.com/apply](https://partners.brokersocket.com/apply).
- It needs a provisioning key (`bsp_...`) made by an owner or admin on the **API Keys** page of the [Partner Hub](https://partners.brokersocket.com). A data key (`bsk_p_...`) or a workspace key (`bsk_...`) doesn't work here, and no account id is needed.
- `readCapacity()` returns a `PartnerCapacity` with the organization's slots and each environment's region, status and account count.
- `searchServers()` returns a `PartnerServerList` of catalogued MT5 or MT4 servers whose name or company holds `SERVER_SEARCH`. The catalogue doesn't hold every server: `client.brokers.checkServer()` checks a name with MetaQuotes, and this example doesn't call it.
- `listAccounts()` returns one `PartnerAccountList` page of accounts, newest first, with each account's status and what its login may do. `can't trade (read_only)` means the account was connected with its investor password. To read and trade those accounts, use a data key (`bsk_p_...`) with the `Brokersocket` client: see [Trading and market data](https://docs.brokersocket.com/partners-trading).
- `listWebhooks()` returns a `PartnerWebhookList` with every endpoint of the organization.
- What it prints leaves out each webhook's `url` and `secret_hint`. Listing never returns the signing secret (only creating a webhook or rotating its secret does), and a receiver's URL can carry a token of its own, so keep it out of logs.

## Run it

Node 22.18 or later (it runs the TypeScript file directly).

```bash
npm install
cp .env.example .env   # then put in your organization's provisioning key
npm start
```

## What you should see

```text
Capacity: 97 of 120 slots used, 23 available
  london: active, 64 accounts
  new-york: active, 33 accounts

MT5 servers matching "ICMarketsSC": 2
  ICMarketsSC-Demo (Raw Trading Ltd)
  ICMarketsSC-MT5 (Raw Trading Ltd)

MT4 servers matching "ICMarketsSC": 1
  ICMarketsSC-Live01 (company not known)

Newest accounts: 3
  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f mt5 510293 on Broker-Live (london): connected, can trade
    Your user usr_9481a, your account acct_4421
  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e70 mt4 2100458 on Broker-Demo (new-york): connected, can't trade (read_only)
    Your user usr_9481a
  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e71 mt5 733104 on Broker-Live (london): error (login_unknown), trading not known yet
    Your user usr_2207c, your account acct_5100

Webhooks: 2
  wh_01j7k3m9qf2v8s5t6x4b0c1d2e "Production": active
    Events: *
  wh_01j7k3m9qf2v8s5t6x4b0c1d2f "Staging": auto_paused
    Events: account.connected, account.status
    Last failure: HTTP 500
```

See the [Partner API guide](https://docs.brokersocket.com/partners) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
