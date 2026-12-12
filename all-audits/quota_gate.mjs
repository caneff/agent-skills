// `node quota_gate.mjs <research-queue>/plan.ts < usage.json`: is leftover quota
// left, by the rule the research-queue drainer uses (#2429)? The rule and its
// numbers are `plan.ts`'s; this only hands it the snapshot and a one-job queue.
// Prints {"open": bool, "reason": string}. A snapshot that is not one exits 1.
//
// One difference from the drainer, which assumes an idle account when the
// snapshot is missing or older than MAX_SNAPSHOT_AGE_HOURS: an unattended ticket
// source does not. Unknown is not headroom, so both exit 1, and the failed unit
// is how a publisher that stopped gets seen.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const { plan, DEFAULT_THRESHOLDS, MAX_SNAPSHOT_AGE_HOURS } = await import(
  pathToFileURL(resolve(process.argv[2])).href
);

const snapshot = JSON.parse(readFileSync(0, "utf8"));
const { capturedAt, sessionUsage, weeklyUsage, weeklyResetAt } = snapshot;
if (
  ![sessionUsage, weeklyUsage].every(Number.isFinite) ||
  ![capturedAt, weeklyResetAt].every((s) => Number.isFinite(Date.parse(s)))
) {
  throw new Error("usage snapshot has a missing or malformed field: " + JSON.stringify(snapshot));
}

const now = new Date();
const ageHours = (now - Date.parse(capturedAt)) / 3_600_000;
if (!(ageHours >= 0 && ageHours <= MAX_SNAPSHOT_AGE_HOURS)) {
  throw new Error(`stale_snapshot (captured ${capturedAt})`);
}
const { jobsToRun, stopReason } = plan(
  { now: now.toISOString(), sessionUsage, weeklyUsage, weeklyResetAt },
  "## Queue\n\n### scheduled audit\n",
  DEFAULT_THRESHOLDS
);
console.log(JSON.stringify({ open: jobsToRun.length > 0, reason: stopReason }));
