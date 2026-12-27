// A workspace's trade journal, read with the API key. It only reads.
//
// trades(), stats(), playbooks() and tags() return the API's answers whole, as the SDK's types,
// to use in your own code.

import {
  Brokersocket,
  type JournalPlaybookList,
  type JournalStats,
  type JournalTagList,
  type JournalTotals,
  type JournalTradePage,
} from "brokersocket";

function required(name: string): string {
  const value = process.env[name];
  if (!value) stop(`Set ${name} (see .env.example).`);
  return value;
}

function stop(message: string): never {
  console.error(message);
  process.exit(1);
}

const ACCOUNT = required("BROKERSOCKET_ACCOUNT");

/** The latest trades on one account. */
async function listTrades(client: Brokersocket, account: string): Promise<JournalTradePage> {
  return client.journal.trades({ account, per_page: 10 });
}

/** The statistics of the account's closed trades. */
async function tradeStats(client: Brokersocket, account: string): Promise<JournalStats> {
  return client.journal.stats({ account });
}

/** Every playbook, with its checklist and figures. */
async function listPlaybooks(client: Brokersocket): Promise<JournalPlaybookList> {
  return client.journal.playbooks();
}

/** Every tag of the workspace. */
async function listTags(client: Brokersocket): Promise<JournalTagList> {
  return client.journal.tags();
}

function money(value: number | null, currency: string | null): string {
  if (value === null) return "not known";
  if (currency === null) return value.toFixed(2);
  return `${value.toFixed(2)} ${currency}`;
}

function percent(fraction: number | null): string {
  if (fraction === null) return "not known";
  return `${(fraction * 100).toFixed(1)}%`;
}

function ratio(value: number | null): string {
  if (value === null) return "not known";
  return value.toFixed(2);
}

function totalsText(totals: JournalTotals): string {
  return (
    `${totals.trades} closed, win rate ${percent(totals.win_rate)}, ` +
    `net ${money(totals.net, totals.currency)}, ` +
    `profit factor ${ratio(totals.profit_factor)}, average R ${ratio(totals.avg_r)}`
  );
}

function printTrades(page: JournalTradePage): void {
  console.log(`Trades: ${page.total}`);
  for (const trade of page.trades) {
    const review = trade.reviewed ? "reviewed" : "not reviewed";
    console.log(
      `  ${trade.id} ${trade.symbol} ${trade.side} ${trade.volume.toFixed(2)} lots, ` +
        `net ${money(trade.net, trade.currency)}, R ${ratio(trade.r)}, ${review}`,
    );
  }
}

function printStats(stats: JournalStats): void {
  const totals = stats.totals;
  console.log("Stats:");
  console.log(`  Closed trades: ${totals.trades}`);
  console.log(`  Win rate: ${percent(totals.win_rate)}`);
  console.log(`  Net: ${money(totals.net, totals.currency)}`);
  console.log(`  Profit factor: ${ratio(totals.profit_factor)}`);
  console.log(`  Average R: ${ratio(totals.avg_r)}`);
  console.log(`  Total R: ${ratio(totals.total_r)}`);
}

function printPlaybooks({ playbooks }: JournalPlaybookList): void {
  console.log(`Playbooks: ${playbooks.length}`);
  for (const book of playbooks) {
    console.log(`  ${book.id} "${book.name}"`);
    console.log(`    Checklist: ${book.checks.length}`);
    for (const check of book.checks) console.log(`      - ${check.label}`);
    console.log(`    All trades: ${totalsText(book.totals)}`);
    console.log(`    Followed every check: ${totalsText(book.followed)}`);
    console.log(`    Broke a check: ${totalsText(book.broken)}`);
  }
}

function printTags({ tags }: JournalTagList): void {
  console.log(`Tags: ${tags.length}`);
  for (const tag of tags) console.log(`  ${tag.id} ${tag.name} (${tag.kind})`);
}

// BROKERSOCKET_BASE_URL is for tests against a local mock. Leave it unset.
const client = new Brokersocket({ baseUrl: process.env.BROKERSOCKET_BASE_URL }); // reads BROKERSOCKET_API_KEY
const trades = await listTrades(client, ACCOUNT);
const stats = await tradeStats(client, ACCOUNT);
const playbooks = await listPlaybooks(client);
const tags = await listTags(client);
// updateTrade() and updateDay() write reviews and notes, never anything at the broker.
// This example doesn't call them.
printTrades(trades);
console.log();
printStats(stats);
console.log();
printPlaybooks(playbooks);
console.log();
printTags(tags);
