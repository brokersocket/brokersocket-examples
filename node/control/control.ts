// The workspace's Trade copiers and webhooks, read with the API key. It only reads.
//
// listCopiers() and listWebhooks() return the API's answers whole ({ copiers: [...] } and
// { webhooks: [...] }), to use in your own code. What this script prints leaves out each webhook's
// URL and secret hint: a receiver's URL can carry a token of its own, so keep it out of logs.

import { Brokersocket, type CopierAccount, type CopierList, type WebhookList } from "brokersocket";

/** Every copier of the key's workspace, the sandbox copier last. */
async function listCopiers(client: Brokersocket): Promise<CopierList> {
  return client.copiers.list();
}

/** Every webhook of the key's workspace, oldest first. */
async function listWebhooks(client: Brokersocket): Promise<WebhookList> {
  return client.webhooks.list();
}

/** An account as a copier sees it. `platform` is "mt5", "mt4" or "ctrader". */
function describeAccount(account: CopierAccount): string {
  return `${account.platform} ${account.login} on ${account.server} (${account.location})`;
}

function printCopiers({ copiers }: CopierList): void {
  console.log(`Copiers: ${copiers.length}`);
  for (const copier of copiers) {
    const sandbox = copier.is_sandbox ? " (sandbox)" : "";
    const killSwitch = copier.kill_switch ? "engaged" : "off";
    const applied = copier.applied ? "applied" : "not applied on every host yet";
    console.log(`  ${copier.id} "${copier.name}"${sandbox}: ${copier.status}`);
    console.log(`    Kill switch ${killSwitch}, revision ${copier.revision} ${applied}`);
    console.log(`    Master    ${describeAccount(copier.master)}`);
    for (const follower of copier.followers) {
      // Only the Follower's own setting: an enabled Follower copies nothing while the copier
      // is paused or blocked or its kill switch is engaged.
      const setting = follower.enabled ? "enabled" : "disabled";
      console.log(`    Follower  ${describeAccount(follower.account)}, ${setting}`);
    }
    const { symbols, last_24h: last24h } = copier;
    console.log(
      `    Symbols: ${symbols.confirmed} confirmed, ${symbols.to_check} to check, ${symbols.unmapped} unmapped`,
    );
    if (last24h !== null) {
      console.log(`    Last 24 h: ${last24h.copied} copied, ${last24h.skipped} skipped`);
    }
  }
}

function printWebhooks({ webhooks }: WebhookList): void {
  console.log(`Webhooks: ${webhooks.length}`);
  for (const webhook of webhooks) {
    // Not the URL or the secret hint: see the comment at the top.
    const scope = webhook.accounts === null ? "every account" : `${webhook.accounts.length} account(s)`;
    console.log(`  ${webhook.id} "${webhook.name}": ${webhook.status}, ${scope}`);
    console.log(`    Events: ${webhook.events.join(", ")}`);
    const { health, stats } = webhook;
    console.log(`    Last 24 h: ${stats.delivered_24h} delivered, ${stats.failed_24h} failed`);
    console.log(`    Failed in a row: ${health.consecutive_failures}`);
  }
}

// BROKERSOCKET_BASE_URL is for tests against a local mock. Leave it unset.
const client = new Brokersocket({ baseUrl: process.env.BROKERSOCKET_BASE_URL }); // reads BROKERSOCKET_API_KEY
printCopiers(await listCopiers(client));
console.log();
printWebhooks(await listWebhooks(client));
