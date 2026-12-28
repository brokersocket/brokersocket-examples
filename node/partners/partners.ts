// A partner organization's capacity, broker servers, accounts and webhooks, read with a
// provisioning key. It only reads.
//
// readCapacity(), searchServers(), listAccounts() and listWebhooks() return the API's answers
// whole, as the SDK's types, to use in your own code. What this script prints leaves out each
// webhook's URL and secret hint: a receiver's URL can carry a token of its own, so keep it out of
// logs.

import {
  BrokersocketPartners,
  type PartnerAccount,
  type PartnerAccountList,
  type PartnerCapacity,
  type PartnerPlatform,
  type PartnerServerList,
  type PartnerWebhookList,
} from "brokersocket";

// Part of a server's or company's name.
const SERVER_SEARCH = "ICMarketsSC";

/** How many account slots the organization has, uses and has left. */
async function readCapacity(client: BrokersocketPartners): Promise<PartnerCapacity> {
  return client.capacity();
}

/** The catalogued servers of one platform whose name or company holds SERVER_SEARCH. */
async function searchServers(client: BrokersocketPartners, platform: PartnerPlatform): Promise<PartnerServerList> {
  return client.brokers.servers(platform, { q: SERVER_SEARCH, limit: 5 });
}

/** One page of the organization's accounts, newest first. */
async function listAccounts(client: BrokersocketPartners): Promise<PartnerAccountList> {
  return client.accounts.list({ limit: 10 });
}

/** Every webhook endpoint of the organization. */
async function listWebhooks(client: BrokersocketPartners): Promise<PartnerWebhookList> {
  return client.webhooks.list();
}

function tradingText(account: PartnerAccount): string {
  if (account.trade_allowed === null) return "trading not known yet";
  if (account.trade_allowed) return "can trade";
  return `can't trade (${account.trade_disabled_reason})`;
}

function printCapacity(capacity: PartnerCapacity): void {
  console.log(
    `Capacity: ${capacity.slots_used} of ${capacity.committed_slots} slots used, ${capacity.slots_available} available`,
  );
  for (const environment of capacity.environments) {
    console.log(`  ${environment.region}: ${environment.status}, ${environment.accounts} accounts`);
  }
}

function printServers(platform: PartnerPlatform, { servers }: PartnerServerList): void {
  console.log(`${platform.toUpperCase()} servers matching "${SERVER_SEARCH}": ${servers.length}`);
  for (const server of servers) {
    const company = server.company ?? "company not known";
    console.log(`  ${server.server} (${company})`);
  }
}

function printAccounts({ accounts, next_cursor: nextCursor }: PartnerAccountList): void {
  console.log(`Newest accounts: ${accounts.length}`);
  for (const account of accounts) {
    const reason = account.status_reason === null ? "" : ` (${account.status_reason})`;
    console.log(
      `  ${account.account_id} ${account.platform} ${account.login} on ${account.server} ` +
        `(${account.region}): ${account.status}${reason}, ${tradingText(account)}`,
    );
    let yours = `    Your user ${account.external_user_id}`;
    if (account.external_account_id !== null) {
      yours += `, your account ${account.external_account_id}`;
    }
    console.log(yours);
  }
  if (nextCursor !== null) {
    console.log("  There are more: pass next_cursor as cursor to read the next page");
  }
}

function printWebhooks({ webhooks }: PartnerWebhookList): void {
  console.log(`Webhooks: ${webhooks.length}`);
  for (const webhook of webhooks) {
    // Not the URL or the secret hint: see the comment at the top.
    console.log(`  ${webhook.id} "${webhook.name}": ${webhook.status}`);
    console.log(`    Events: ${webhook.events.join(", ")}`);
    if (webhook.last_failure !== null) {
      console.log(`    Last failure: ${webhook.last_failure}`);
    }
  }
}

// BROKERSOCKET_PARTNER_BASE_URL is for tests against a local mock. Leave it unset.
const client = new BrokersocketPartners({
  baseUrl: process.env.BROKERSOCKET_PARTNER_BASE_URL,
}); // reads BROKERSOCKET_PARTNER_KEY
const capacity = await readCapacity(client);
const mt5Servers = await searchServers(client, "mt5");
const mt4Servers = await searchServers(client, "mt4");
const accounts = await listAccounts(client);
const webhooks = await listWebhooks(client);
printCapacity(capacity);
console.log();
printServers("mt5", mt5Servers);
console.log();
printServers("mt4", mt4Servers);
console.log();
printAccounts(accounts);
console.log();
printWebhooks(webhooks);
