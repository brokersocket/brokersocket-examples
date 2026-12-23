// An account's trading rules, their live status and a preview, read with the API key. It changes
// nothing.
//
// listRules(), ruleStatus() and previewRule() return the API's answers whole, as the SDK's types,
// to use in your own code.

import {
  Brokersocket,
  type PreviewRule,
  type RuleAccountStatus,
  type RuleKillSwitchLock,
  type RuleList,
  type RulePreview,
  type RuleStatusList,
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

/** Every rule on one account. */
async function listRules(client: Brokersocket, account: string): Promise<RuleList> {
  return client.rules.list({ account });
}

/** How the account's rules stand now, as its host last answered. */
async function ruleStatus(client: Brokersocket, account: string): Promise<RuleStatusList> {
  return client.rules.status({ account });
}

/** Check a daily loss account rule without saving it. */
async function previewRule(client: Brokersocket, account: string): Promise<RulePreview> {
  const body: PreviewRule = {
    account,
    template: "daily_loss",
    definition: {
      version: 1,
      scope: { type: "account" },
      stages: [
        {
          when: { type: "daily_loss", unit: "percent", value: 4, basis: "higher" },
          // biome-ignore lint/suspicious/noThenProperty: the Rules API names a stage's actions then
          then: [{ type: "flatten" }, { type: "lock" }],
        },
      ],
      reset: { zone: "America/New_York", time: "17:00", auto_lift: true },
      warn_at_percent: 80,
    },
  };
  // Preview stores nothing. `client.rules.create` with the same fields and `monitor_only: true`
  // would save it as a dry run, which records what it would do and changes nothing. A live account
  // rule closes positions and locks the account when its limit is reached.
  return client.rules.preview(body);
}

function printRules({ rules }: RuleList): void {
  console.log(`Rules: ${rules.length}`);
  for (const rule of rules) {
    const dryRun = rule.monitor_only ? "yes" : "no";
    console.log(`  ${rule.id} "${rule.name}": ${rule.status}, dry run: ${dryRun}`);
    console.log(`    ${rule.summary.sentence}`);
  }
}

function describeLock(lock: RuleKillSwitchLock): string {
  if (lock.source === "rule" && lock.name !== null) return `rule "${lock.name}": ${lock.message}`;
  return `${lock.source}: ${lock.message}`;
}

function meterUnit(unit: string, currency: string | null): string {
  if (unit === "money") return currency !== null ? ` ${currency}` : "";
  if (unit === "lots") return " lots";
  return "";
}

function printRuleStates(status: RuleAccountStatus): void {
  console.log(`  Rule states: ${status.rules.length}`);
  for (const rule of status.rules) {
    console.log(`    ${rule.rule}: ${rule.state}`);
    for (const meter of rule.meters) {
      // A meter's limit or used can be null when its engine didn't measure it: never show either
      // as 0.
      const limit: number | null = meter.limit;
      const used: number | null = meter.used;
      if (limit === null) continue;
      const usedText = used === null ? "not known" : `${used}`;
      console.log(`      ${meter.kind}: ${usedText} of ${limit}${meterUnit(meter.unit, status.currency)} used`);
    }
  }
}

function printRuleStatus({ accounts }: RuleStatusList): void {
  for (const account of accounts) {
    console.log(`Status for ${account.account.id} (${account.account.name}):`);
    console.log(`  Host answered: ${account.answered ? "yes" : "no"}`);
    console.log(`  Terminal connected: ${account.connected ? "yes" : "no"}`);
    if (account.answered) {
      if (account.balance === null || account.equity === null || account.currency === null) {
        console.log("  Balance, equity and currency: not known");
      } else {
        console.log(`  Balance ${account.balance} ${account.currency}, equity ${account.equity} ${account.currency}`);
      }
    } else {
      console.log("  Balance, equity and currency: not known (the account's host did not answer)");
    }
    if (account.kill_switch === null) {
      console.log("  Kill switch: not known");
    } else if (!account.kill_switch.engaged) {
      console.log("  Kill switch: off");
    } else {
      console.log("  Kill switch: engaged");
      for (const lock of account.kill_switch.locks) console.log(`    ${describeLock(lock)}`);
    }
    printRuleStates(account);
  }
}

function printPreview(preview: RulePreview): void {
  console.log("Preview (nothing is saved):");
  if (preview.summary === null) {
    console.log("  Sentence: none (fix the errors below)");
  } else {
    console.log(`  Sentence: ${preview.summary.sentence}`);
  }
  if (preview.warnings.length > 0) {
    console.log("  Warnings:");
    for (const warning of preview.warnings) console.log(`    - ${warning}`);
  } else {
    console.log("  Warnings: none");
  }
  const errors = Object.entries(preview.errors);
  if (errors.length > 0) {
    console.log("  Errors:");
    for (const [path, messages] of errors) {
      for (const message of messages) console.log(`    ${path}: ${message}`);
    }
  } else {
    console.log("  Errors: none");
  }
}

// BROKERSOCKET_BASE_URL is for tests against a local mock. Leave it unset.
const client = new Brokersocket({ baseUrl: process.env.BROKERSOCKET_BASE_URL }); // reads BROKERSOCKET_API_KEY
const rules = await listRules(client, ACCOUNT);
const status = await ruleStatus(client, ACCOUNT);
const preview = await previewRule(client, ACCOUNT);
printRules(rules);
console.log();
printRuleStatus(status);
console.log();
printPreview(preview);
