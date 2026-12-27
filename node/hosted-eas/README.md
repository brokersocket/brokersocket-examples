# Hosted EAs (TypeScript)

Lists the workspace's [Hosted EAs](https://docs.brokersocket.com/hosted-eas) accounts and their charts, compiles `sample.mq5`, downloads the compiled program and, with `--upload`, sends it to be scanned for malware. The same script as [`python/hosted-eas`](../../python/hosted-eas). It never attaches, replaces, controls or changes anything on an account.

- `hostedEas.list()` returns the hosted accounts with their platform, status and chart counts, and the eligible accounts that could host an EA and whether one can be attached now.
- `hostedEas.get(account)` returns each hosted account's status, AutoTrading and each EA with its charts: symbol, timeframe, state and whether the chart may trade. Chart inputs and an EA's WebRequest URLs are never printed: inputs can hold licence keys.
- `hostedEas.compile({ sources, platform: "mt5" })` compiles the source. A failed compile is an answer, not an error: the diagnostics are printed as `file:line:column severity: message` and the example exits 1 before downloading or uploading.
- `hostedEas.downloadCompiled(downloadUrl)` fetches the program and prints its file name, byte size and SHA-256.
- With `--upload`, the SDK sends the compiled program for scanning and prints the scan status. Uploading attaches nothing: `attach()` with what upload returned is the next step, it restarts the account's terminal, and a new chart only observes unless `allow_trading` is true. `BROKERSOCKET_ACCOUNT` is needed only with `--upload`, and must be an MT5 account's id because the compiled program is for MT5.
- The compile grant and `compile_url`, the `download_url`, and the upload grants and URL are secrets and are never printed: whoever holds a grant or a link can use it until it expires.

## Run it

Node 22.18 or later (it runs the TypeScript file directly).

```bash
npm install
cp .env.example .env   # put in your workspace's key; an MT5 account's id is needed only with --upload
npm start
npm start -- --upload
```

## What you should see

Without `--upload`:

```text
Hosted accounts: 1
  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f: mt5, enabled, charts: 1 (1 running, 0 failed)
Eligible accounts: 1
  acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e70: mt5, can attach now: yes

Account acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f (ExampleBroker-Demo, 5058427372): enabled
  AutoTrading: on
  EAs: 1
    Grid.ex5 (3f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f):
      EURUSD H1: running, may trade: no

Compile: compiled (sample.mq5): 0 errors, 0 warnings, 1400 ms
Downloaded sample.ex5: 1041 bytes, SHA-256 f212e54a86a09210b90cfe22057fe15a34744ea9643f026d23a0ed8f7e60f983
Not uploaded: run with --upload to send the compiled program for scanning.
```

With `--upload`, the last line is instead:

```text
Uploaded sample.ex5: scan clean, SHA-256 f212e54a86a09210b90cfe22057fe15a34744ea9643f026d23a0ed8f7e60f983
```

See the [Hosted EAs guide](https://docs.brokersocket.com/hosted-eas) in the docs.

MetaTrader is a trademark of MetaQuotes Ltd. Brokersocket is not affiliated with MetaQuotes.
