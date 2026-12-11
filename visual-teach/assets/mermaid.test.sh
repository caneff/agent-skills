#!/usr/bin/env bash
# mermaid.js: pure-JS toRgb CSS Color 4 normalization without touching canvas.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$(node -e '
const assert = require("assert");
global.document = {
  createElement() {
    throw new Error("canvas forbidden");
  },
};
const m = require(process.argv[1]);
const cases = [
  // Safe pass-through formats accepted by mermaid
  ["rgb(255, 255, 255)", "rgb(255, 255, 255)"],
  ["rgba(10, 20, 30, 0.5)", "rgba(10, 20, 30, 0.5)"],
  ["#13171d", "#13171d"],
  // color(srgb ...)
  ["color(srgb 0.964078 0.964863 0.966745)", "rgb(246,246,247)"],
  ["color(srgb 1 0 0 / 0.5)", "rgba(255,0,0,0.5)"],
  ["color(srgb 50% 0% 100%)", "rgb(128,0,255)"],
  ["color(srgb 1.5 -0.2 0.5)", "rgb(255,0,128)"],
  ["color(srgb none 0.5 1)", "rgb(0,128,255)"],
  ["color(srgb 1 0 0 / 1e-7)", "rgba(255,0,0,0)"],
  // oklab(...) — achromatic, chromatic, % scaled by 0.4, and sRGB linear toe
  ["oklab(1 0 0)", "rgb(255,255,255)"],
  ["oklab(0 0 0)", "rgb(0,0,0)"],
  ["oklab(0.07937 0 0)", "rgb(2,2,2)"],
  ["oklab(0.627955 0.224863 0.125846)", "rgb(255,0,0)"],
  ["oklab(62.7955% 56.2158% 31.4615% / 50%)", "rgba(255,0,0,0.5)"],
  // oklch(...) — bare degree hue, --vt-accent-soft, none hue, % chroma
  ["oklch(0.627955 0.257683 29.2339)", "rgb(255,0,0)"],
  ["oklch(62.7955% 64.4208% 29.2339)", "rgb(255,0,0)"],
  ["oklch(0.965889 0.0156127 257.863)", "rgb(237,244,255)"],
  ["oklch(0 0 none / 50%)", "rgba(0,0,0,0.5)"],
  // Fail closed to null on non-string, malformed, or unsupported color spaces
  [null, null],
  [undefined, null],
  [123, null],
  ["", null],
  ["color()", null],
  ["oklab()", null],
  ["oklch()", null],
  ["color(srgb 1 0 0", null],
  ["color(srgb nope 0 0)", null],
  ["color(srgb 1 0 0 / )", null],
  ["color(srgb 1 0 0 / 0.5 / 0.5)", null],
  ["color(display-p3 1 0 0)", null],
  ["oklch(bad)", null],
  ["oklch(0.5 0.1 20deg)", null],
  ["oklab(1 2)", null],
  ["lab(90 5 5)", null],
  ["lch(90 10 200)", null],
];
for (const [input, want] of cases) {
  const got = m.toRgb(input);
  assert.strictEqual(
    got,
    want,
    "toRgb(" + JSON.stringify(input) + "): got " + JSON.stringify(got) + ", want " + JSON.stringify(want)
  );
}
' "$here/mermaid.js" 2>&1)
rc=$?
if [[ $rc -ne 0 ]]; then
  echo "FAIL: $out"
  exit 1
fi
echo "ALL PASS"
