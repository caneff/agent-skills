#!/usr/bin/env node
// Shortens one link at tinyurl.com through a Chrome it drives over CDP (#2589), for the Penpa+ links LMD
// cannot hold: it saves a long one as an empty href (docs/research/2026-11-06-lmd-upload-and-submit-forms.md).
//
//   node tinyurl.mjs --endpoint http://127.0.0.1:9334 --url <long link> [--base-url https://tinyurl.com]
//     [--timeout-ms 30000]
//
// In real use Windows `node.exe` runs it against the stream browser on 9334; the caller checks the stream
// gate first. In one new tab it opens tinyurl's `api-create.php?url=<link>`, which answers with the short
// link as text and needs no login and no form. It then asks the short link for its redirect and prints the
// short link, alone on one line, only when `Location` is the long link exactly. Anything else exits 1 with
// "tinyurl: <error>" on stderr and prints no link; a usage error exits 2.
import { parseArgs } from "node:util";
import { DriverError, fail, withTab } from "./cdp.mjs";

class UsageError extends Error {}

async function main() {
  const { values: a } = parseArgs({
    args: process.argv.slice(2),
    options: {
      endpoint: { type: "string" }, url: { type: "string" },
      "base-url": { type: "string", default: "https://tinyurl.com" }, "timeout-ms": { type: "string", default: "30000" },
    },
  });
  for (const k of ["endpoint", "url"]) if (!a[k]) throw new UsageError(`--${k} is required`);
  const timeoutMs = Number(a["timeout-ms"]);
  if (!(timeoutMs > 0)) throw new UsageError(`--timeout-ms must be a positive number, got ${a["timeout-ms"]}`);
  const base = a["base-url"].replace(/\/+$/, "");

  const answer = await withTab(a.endpoint.replace(/\/+$/, ""), timeoutMs, async (tab) => {
    await tab.navigate(`${base}/api-create.php?url=${encodeURIComponent(a.url)}`);
    return String(await tab.evaluate("document.body?.innerText ?? ''")).trim();
  });
  const alias = answer.startsWith(`${base}/`) ? answer.slice(base.length + 1) : "";
  if (!/^[A-Za-z0-9_-]+$/.test(alias)) fail(`${base} answered with no short link: ${answer.slice(0, 300)}`);

  let response;
  try {
    response = await fetch(answer, { redirect: "manual", signal: AbortSignal.timeout(timeoutMs) });
  } catch (e) { fail(`cannot check ${answer}: ${e.cause?.message ?? e.message}`); }
  const to = response.headers.get("location");
  if (response.status < 300 || response.status > 399) fail(`${answer} answered ${response.status}, not a redirect`);
  if (to !== a.url) fail(`${answer} redirects to ${to}, not to the link given`);
  return answer;
}

main().then((link) => process.stdout.write(`${link}\n`), (e) => {
  const usage = e instanceof UsageError;
  process.stderr.write(`tinyurl: ${usage || e instanceof DriverError ? e.message : e.stack}\n`);
  process.exitCode = usage ? 2 : 1;
});
