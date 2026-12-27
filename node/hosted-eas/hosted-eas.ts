// Hosted EAs: list the hosted accounts, inspect their charts, compile sample.mq5, download the
// program and, with --upload, send it to be scanned.
//
// It never attaches, replaces, controls or changes anything on an account. list(), get(),
// compile() and downloadCompiled() return the SDK's types, to use in your own code.

import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { parseArgs } from "node:util";
import {
  Brokersocket,
  type EaAccountList,
  type EaCompileResult,
  type EaDetail,
  type EaDiagnostic,
  type EaUploaded,
  PaymentRequired,
} from "brokersocket";

const SAMPLE = new URL("./sample.mq5", import.meta.url);
const UNPAID = "Hosted EAs on this account aren't paid for: open its Hosted EA page in the dashboard, then try again.";

function stop(message: string): never {
  console.error(message);
  process.exit(1);
}

function onOff(value: boolean | null): string {
  if (value === null) return "not known";
  return value ? "on" : "off";
}

function printAccounts(listing: EaAccountList): void {
  console.log(`Hosted accounts: ${listing.accounts.length}`);
  for (const account of listing.accounts) {
    console.log(
      `  ${account.id}: ${account.platform}, ${account.status}, charts: ${account.chart_count} (${account.active_charts} running, ${account.failed_charts} failed)`,
    );
  }
  console.log(`Eligible accounts: ${listing.eligible.length}`);
  for (const account of listing.eligible) {
    const canAttach = account.can_attach_now ? "yes" : "no";
    console.log(`  ${account.id}: ${account.platform}, can attach now: ${canAttach}`);
  }
}

function printAccount(account: EaDetail): void {
  console.log(`Account ${account.id} (${account.server}, ${account.login}): ${account.status}`);
  console.log(`  AutoTrading: ${onOff(account.auto_trading)}`);
  console.log(`  EAs: ${account.files.length}`);
  for (const file of account.files) {
    console.log(`    ${file.name} (${file.id}):`);
    // Chart inputs can hold licence keys and an EA's WebRequest URLs are private: print neither.
    for (const chart of file.charts) {
      const state = chart.report === null ? "not known" : chart.report.state;
      const mayTrade = chart.allow_trading ? "yes" : "no";
      console.log(`      ${chart.symbol} ${chart.timeframe}: ${state}, may trade: ${mayTrade}`);
    }
  }
}

function diagnosticText(diagnostic: EaDiagnostic): string {
  const line = diagnostic.line === null ? "not known" : String(diagnostic.line);
  const column = diagnostic.column === null ? "not known" : String(diagnostic.column);
  return `${diagnostic.file}:${line}:${column} ${diagnostic.severity}: ${diagnostic.message}`;
}

function printCompile(result: EaCompileResult): void {
  console.log(
    `Compile: ${result.status} (${result.entry_file}): errors ${result.errors}, warnings ${result.warnings}, ${result.compile_ms} ms`,
  );
  for (const diagnostic of result.diagnostics) console.log(`  ${diagnosticText(diagnostic)}`);
}

function printUploaded(uploaded: EaUploaded): void {
  for (let i = 0; i < uploaded.files.length; i++) {
    const file = uploaded.files[i];
    const scan = uploaded.scans[i];
    console.log(`Uploaded ${file.name}: scan ${scan.status}, SHA-256 ${scan.sha256}`);
  }
}

async function main(): Promise<void> {
  const { values: options } = parseArgs({
    options: { upload: { type: "boolean", default: false } },
  });
  const upload = options.upload === true;
  const account = process.env.BROKERSOCKET_ACCOUNT;
  if (upload && !account) stop("Set BROKERSOCKET_ACCOUNT to an MT5 account id (see .env.example) to upload.");

  // BROKERSOCKET_BASE_URL is for tests against a local mock. Leave it unset.
  const client = new Brokersocket({ baseUrl: process.env.BROKERSOCKET_BASE_URL }); // reads BROKERSOCKET_API_KEY
  const listing = await client.hostedEas.list();
  printAccounts(listing);
  console.log();
  for (const row of listing.accounts) {
    printAccount(await client.hostedEas.get(row.id));
    console.log();
  }

  const source = new Uint8Array(readFileSync(SAMPLE));
  const compiled = await client.hostedEas.compile({
    sources: [{ name: "sample.mq5", content: source }],
    platform: "mt5",
  });
  // The compile grant and compile_url, the download_url, and the upload grants and url are
  // secrets: whoever holds a grant or a link can use it until it expires, so never print them.
  printCompile(compiled);
  if (compiled.status === "failed") {
    process.exitCode = 1;
    return;
  }

  const program = await client.hostedEas.downloadCompiled(compiled.download_url);
  const digest = createHash("sha256").update(program).digest("hex");
  console.log(`Downloaded ${compiled.file}: ${program.length} bytes, SHA-256 ${digest}`);

  if (upload && account) {
    // Uploading attaches nothing. attach() with what upload returned is the next step: it
    // restarts the account's terminal, and a new chart only observes unless allow_trading is
    // true. This example never calls attach, replace, control or anything else that changes an
    // account.
    try {
      const uploaded = await client.hostedEas.uploadFiles(account, [
        { name: compiled.file, kind: "expert", content: program },
      ]);
      printUploaded(uploaded);
    } catch (error) {
      if (error instanceof PaymentRequired) {
        console.error(UNPAID);
        process.exitCode = 1;
        return;
      }
      throw error;
    }
  } else {
    console.log("Not uploaded: run with --upload to send the compiled program for scanning.");
  }
}

await main();
