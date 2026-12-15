// What one `lmd_driver.mjs` run was asked to do: its command line, page template, values.json and PNG, read
// and checked before anything touches Chrome or LMD. The driver's header lists the flags and keys.
import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import { DriverError, fail, timeoutFrom, UsageError } from "./cdp.mjs";

export const IMAGE_PLACEHOLDER = "{{IMAGE_ID}}";
const MAX_UPLOAD_BYTES = 4194304; // the upload form's MAX_FILE_SIZE
// LMD strips any other character from a solution code silently (its help page and the form's hint:
// "Letters, numbers and ()<>~+-*= /\|!#$%&"). Letters are uppercased, so lowercase is kept.
const CODE_ALLOWED = /^[A-Za-z0-9()<>~+\-*= /\\|!#$%&]*$/;
const EDIT_KEYS = ["title", "code", "difficulty", "labels", "freetags", "codedescr_en", "comment"];
const VALUE_KEYS = ["slug", "title", "code", "difficulty", "sudoku", "labels", "freetags", "codedescr_en"];

function readText(file, what) {
  try { return readFileSync(file, "utf8"); } catch (e) { fail(`cannot read the ${what} ${file}: ${e.message}`); }
}

// The checks both modes share on one values key, each refusing what LMD would silently alter or reject.
function checkValue(v, k) {
  switch (k) {
    case "slug": case "title": case "code": case "comment":
      if (typeof v[k] !== "string" || !v[k].trim()) fail(`values.${k} must be a non-empty string`);
      if (k === "code" && !CODE_ALLOWED.test(v.code)) {
        const bad = [...new Set([...v.code].filter((c) => !CODE_ALLOWED.test(c)))].join("");
        fail(`the solution code ${JSON.stringify(v.code)} has characters LMD would strip: ${JSON.stringify(bad)}`);
      }
      break;
    case "codedescr_en": case "freetags":
      if (typeof v[k] !== "string") fail(`values.${k} must be a string`);
      break;
    case "difficulty":
      if (!Number.isInteger(v.difficulty) || v.difficulty < 1 || v.difficulty > 5) fail(`values.difficulty must be 1-5, got ${JSON.stringify(v.difficulty)}`);
      break;
    case "sudoku":
      if (v.sudoku !== "Ja" && v.sudoku !== "Nein") fail(`values.sudoku must be "Ja" or "Nein", got ${JSON.stringify(v.sudoku)}`);
      break;
    case "labels":
      if (!Array.isArray(v.labels) || !v.labels.every(Number.isInteger)) fail("values.labels must be a list of label numbers");
      if (v.labels.includes(25)) fail("label 25 (Online solving tool) is never used; drop it from values.labels");
      break;
  }
}

function readValues(file) {
  let v;
  try { v = JSON.parse(readText(file, "values file")); } catch (e) { if (e instanceof DriverError) throw e; fail(`the values file ${file} is not JSON: ${e.message}`); }
  if (v === null || typeof v !== "object" || Array.isArray(v)) fail(`the values file ${file} is not a JSON object`);
  return v;
}

export function readInputs(argv) {
  const { values: a } = parseArgs({
    args: argv,
    options: {
      endpoint: { type: "string" }, png: { type: "string" }, template: { type: "string" }, edit: { type: "string" },
      values: { type: "string" }, "image-id": { type: "string" }, "base-url": { type: "string", default: "https://logic-masters.de" },
      "timeout-ms": { type: "string", default: "30000" },
    },
  });
  const edit = a.edit !== undefined;
  for (const k of edit ? ["endpoint", "template"] : ["endpoint", "png", "template", "values"]) if (!a[k]) throw new UsageError(`--${k} is required`);
  // LMD's ids are digits and capital letters ("001626", "0015HL"); anything else would corrupt <img:ID>.
  if (a["image-id"] !== undefined && !/^[0-9A-Z]+$/.test(a["image-id"])) {
    throw new UsageError(`--image-id must be an LMD image id (digits and capital letters), got ${JSON.stringify(a["image-id"])}`);
  }
  if (edit) {
    if (!/^[0-9A-Z]+$/.test(a.edit)) throw new UsageError(`--edit must be an LMD puzzle id (digits and capital letters), got ${JSON.stringify(a.edit)}`);
    if (a.png !== undefined && a["image-id"] !== undefined) throw new UsageError("--png and --image-id do not go together with --edit: give the one image the page shows");
  }
  const timeoutMs = timeoutFrom(a["timeout-ms"]);
  const common = { endpoint: a.endpoint.replace(/\/+$/, ""), base: a["base-url"].replace(/\/+$/, ""), timeoutMs };
  const template = readText(a.template, edit ? "page file" : "page template");
  // LMD saves a long Penpa+ href as an empty one, and which part sets that off is not known, so the page
  // links a TinyURL (tinyurl.mjs) however the Penpa+ address is written: any path, quoted or not.
  if (/href\s*=\s*["']?[^"'>\s]*\/penpa-edit(?:\/[^"'>\s]*?)?[#?]/i.test(template)) {
    fail("the page has a Penpa+ link in an href, where LMD has emptied a long one: link its TinyURL (tinyurl.mjs)");
  }
  const readPng = () => {
    const png = path.resolve(a.png);
    let size;
    try { size = statSync(png).size; } catch (e) { fail(`cannot read the PNG ${png}: ${e.message}`); }
    if (size > MAX_UPLOAD_BYTES) fail(`the PNG is ${size} bytes, over LMD's upload limit of ${MAX_UPLOAD_BYTES}`);
    return png;
  };
  if (edit) {
    // An empty file would post a blank page over the live one, and LMD would answer "changed".
    if (!template.trim()) fail(`the page file ${a.template} is empty: edit mode would blank the live page`);
    // A new image (--png or --image-id, #1847) fills the page's placeholder; without one the page goes as it is.
    const image = a.png !== undefined || a["image-id"] !== undefined;
    if (image && !template.includes(IMAGE_PLACEHOLDER)) fail(`the page file has no ${IMAGE_PLACEHOLDER} placeholder for the new image`);
    if (!image && template.includes(IMAGE_PLACEHOLDER)) fail(`the page file still has a ${IMAGE_PLACEHOLDER} placeholder: edit mode posts the page as it is`);
    const v = a.values === undefined ? {} : readValues(a.values);
    // The edit form has no Sudoku question; a slug names an upload, so only an edit with --png takes one.
    const keys = a.png !== undefined ? [...EDIT_KEYS, "slug"] : EDIT_KEYS;
    for (const k of Object.keys(v)) if (!keys.includes(k)) fail(`values.${k} does not apply to this edit (it takes ${keys.join(", ")})`);
    if (a.png !== undefined && !Object.hasOwn(v, "slug")) fail("an edit with --png needs values.slug, the name the image is uploaded under");
    // LMD refuses a change to an active puzzle without a revision comment and saves nothing (#2635).
    if (!Object.hasOwn(v, "comment")) {
      fail(`${a.values === undefined ? "no --values given" : "values.comment is missing"}: LMD needs a revision comment (values.comment) to save an edit`);
    }
    for (const k of Object.keys(v)) checkValue(v, k);
    const { slug, ...form } = v;
    return { ...common, edit: a.edit, template, form, png: a.png === undefined ? null : readPng(), slug, imageId: a["image-id"] ?? null };
  }
  const png = readPng();
  if (!template.includes(IMAGE_PLACEHOLDER)) fail(`the page template has no ${IMAGE_PLACEHOLDER} placeholder`);
  const v = readValues(a.values);
  // A missing key is refused, never defaulted: each value is one the user confirmed.
  for (const k of VALUE_KEYS) if (!Object.hasOwn(v, k)) fail(`the values file has no "${k}"`);
  for (const k of VALUE_KEYS) checkValue(v, k);
  return { ...common, png, template, imageId: a["image-id"] ?? null, form: Object.fromEntries(VALUE_KEYS.map((k) => [k, v[k]])) };
}
