// Stream an account's live prices over a WebSocket and print each event. It only reads.
//
// The stream pushes a symbol's bid and ask as the broker sends them, so there is nothing to poll.
// The SDK reconnects on its own when the stream drops, and asks again for the same symbols, so a
// second `connected` event means it reconnected. It stops for good when the key is refused, rolled
// or revoked (AuthenticationError) or the account is gone (NotFound). Ctrl+C closes the stream.

import { AuthenticationError, Brokersocket, BrokersocketError, NotFound } from "brokersocket";

const ACCOUNT = process.env.BROKERSOCKET_ACCOUNT;
if (!ACCOUNT) {
  console.error("Set BROKERSOCKET_ACCOUNT (see .env.example).");
  process.exit(1);
}
// Up to 50 symbols, comma separated, exactly as your broker names them.
const SYMBOLS = (process.env.BROKERSOCKET_SYMBOLS ?? "EURUSD").split(",").map((name) => name.trim());

/** A tick's time on the broker's server clock: UTC on cTrader, the broker's own time zone on MT5 and MT4. */
function serverClock(timeMsc: number): string {
  return new Date(timeMsc).toISOString().slice(11, 23);
}

/** What the stream watches now, from a `connected` or `subscribed` event. */
function watching(symbols: string[], pending: string[], unknown: string[]): string {
  let text = `Watching ${symbols.join(", ") || "nothing"}`;
  if (pending.length > 0) text += `, waiting for the broker to confirm ${pending.join(", ")}`;
  if (unknown.length > 0) text += `. Not at this broker: ${unknown.join(", ")} (check the account's symbol list)`;
  return text;
}

// BROKERSOCKET_BASE_URL is for tests against a local mock. Leave it unset.
const client = new Brokersocket({ baseUrl: process.env.BROKERSOCKET_BASE_URL }); // reads BROKERSOCKET_API_KEY
const stream = client.account(ACCOUNT).prices.stream(SYMBOLS);
// Ctrl+C closes the stream, which ends the loop below.
process.once("SIGINT", () => stream.close());

try {
  for await (const event of stream) {
    if (event.type === "tick") {
      console.log(`${event.symbol} bid ${event.bid} ask ${event.ask} at ${serverClock(event.time_msc)} server time`);
    } else if (event.type === "connected") {
      console.log(`Stream open on ${event.account}, broker ${event.connected ? "connected" : "away"}`);
      console.log(watching(event.subscribed, event.pending, event.unknown));
    } else if (event.type === "subscribed") {
      console.log(watching(event.symbols, event.pending, event.unknown));
    } else if (event.type === "status") {
      // Ticks stop while the account reconnects to its broker, and the stream stays open.
      const reason = event.reason ?? "no reason given";
      console.log(event.connected ? "Broker connected" : `Broker away (${reason}): no ticks until it reconnects`);
    } else if (event.type === "error") {
      console.log(`Refused ${event.code}: ${event.message}`);
    }
  }
  console.log("The stream closed.");
} catch (error) {
  if (error instanceof AuthenticationError) {
    console.error(`The API key was refused, or rolled or revoked while streaming: ${error.message}`);
  } else if (error instanceof NotFound) {
    console.error(`No such account, or it was removed from the workspace: ${error.message}`);
  } else if (error instanceof BrokersocketError) {
    console.error(`The stream stopped: ${error.message}`);
  } else {
    throw error;
  }
  process.exitCode = 1;
}
