#!/usr/bin/env node
// Posts one puzzle to Logic Masters Deutschland through a Chrome it drives over CDP.
//
//   node lmd_driver.mjs --endpoint http://127.0.0.1:9334 --png <board.png> --template <page.html> \
//     --values <values.json> [--image-id <id>] [--base-url https://logic-masters.de] [--timeout-ms 30000]
//
// In real use Windows `node.exe` runs it against the stream browser on 9334 (WSL cannot reach a Windows
// loopback port); the caller checks the stream gate first. In one new tab it uploads the PNG on LMD's
// file page ("author created", "others may use" unchecked) and reads the new image id, fills the page
// template's {{IMAGE_ID}}, fills the English-only submit form and clicks "Create", which saves the
// puzzle inactive, then reads the new puzzle id off the saved notice's puzzle-page link. It never clicks
// "Aktivieren". It closes its tab and prints one JSON line: {"image_id", "puzzle_id", "puzzle_url", "html"}.
// --image-id names an image already on LMD (an earlier run's upload) and skips the upload; --png is still
// required and still checked.
//
// Edit mode (#1720) changes a puzzle that is already on LMD:
//
//   node lmd_driver.mjs --endpoint http://127.0.0.1:9334 --edit <puzzle-id> --template <page.html> \
//     --values <values.json> [--png <board.png> | --image-id <id>] [--base-url ...] [--timeout-ms ...]
//
// It opens that puzzle's edit form (Raetselportal/Eigene/einstellen.php?id=<id>), replaces the English page
// HTML with the --template file's text as it stands (a literal page: a {{IMAGE_ID}} left in is refused), sets only
// the fields --values names and clicks "Change". With a new board image (#1847) the page file must hold
// {{IMAGE_ID}}, and it is filled with --image-id (an image already on LMD), or with the id of --png, uploaded
// first as a create uploads it, under values.slug, which an edit takes only with --png. Every other field, the activation
// choice and its date fields included, goes back as the form served it; it never visits the puzzle page, so
// it never activates. --values holds any of "title", "code", "difficulty", "labels", "freetags",
// "codedescr_en", checked as for a create, and "comment", the revision comment (a non-empty string) LMD requires to
// change an active puzzle (#1890); every edit needs one, and one without is refused before any request (#2635). An
// inactive puzzle's form has no comment field (#2982): on a form with the activation field "frei" and no "comment"
// the comment is not filled and the output says "comment_posted": false, and any other form without "comment"
// fails. "sudoku" is refused, as the edit form has none. It prints {"puzzle_id", "puzzle_url", "image_id" (only
// with a new image), "comment_posted" (only false, when not filled), "html"}. A failure once an image was uploaded
// or "Change" was clicked prints the {"failed", "uploaded", "image_id", "submitted"} record below.
// The caller re-archives the puzzle afterwards (create-lmd-page/reference/edit-live-page.md).
//
// values.json, every key required: {"slug", "title", "code", "difficulty" (1-5), "sudoku" ("Ja" | "Nein"),
//   "labels" ([<n> of label_<n>]), "freetags" (string), "codedescr_en" (string, may be empty)}.
//
// Any failure exits 1 with "lmd_driver: <error>" on stderr; a usage error exits 2. A failure once an image
// is on LMD also prints one JSON line on stdout, {"failed", "uploaded", "image_id", "submitted"}: what already
// reached LMD, so a rerun can see an image or puzzle no id records. "uploaded" is true once the upload was
// sent, "image_id" is null until it is read (or is --image-id's), "submitted" true once "Create" was clicked.
// Every CDP request, the
// connection to Chrome and each page load has the --timeout-ms deadline; a JavaScript dialog on the page is
// dismissed and is a failure; the tab is closed on every exit. Field names and where the ids appear:
// docs/research/2026-11-06-lmd-upload-and-submit-forms.md.
import { DriverError, fail, UsageError, withTab } from "./cdp.mjs";
import { IMAGE_PLACEHOLDER, readInputs } from "./lmd_inputs.mjs";

const UPLOAD_DESCRIPTION = "author created";
const SAVED_NOTICE = "The puzzle has been saved.";
const CHANGED_NOTICE = "The puzzle has been changed.";
const PUZZLE_PAGE = "/Raetselportal/Raetsel/zeigen.php";
const GERMAN_TEXT = ["htmlcode", "codedescr"];
const DATE_FIELDS = ["day", "month", "year", "hour", "min", "sec"];

// What the page says, for an error report: its URL and its visible text.
const pageReport = async (tab) => {
  const { url, text } = await tab.evaluate("({ url: location.href, text: (document.body?.innerText ?? '').replace(/\\s+/g, ' ').trim().slice(0, 4000) })");
  return `${url}: ${text}`;
};

// Refuses a page without `selector`; a login form there means the browser is logged out.
async function requirePage(tab, selector, what) {
  const { hasForm, login } = await tab.evaluate(
    `({ hasForm: !!document.querySelector(${JSON.stringify(selector)}), login: !!document.querySelector('input[name=pwd]') })`);
  if (hasForm) return;
  if (login) fail(`LMD shows a login page instead of the ${what}: the browser is not logged in (${await tab.evaluate("location.href")})`);
  fail(`the ${what} is not on the page: ${await pageReport(tab)}`);
}

const uploadRows = (tab, name) => tab.evaluate(`[...document.querySelectorAll('table.upload_list_gross tr')]
  .map((tr) => ({ name: tr.querySelector('span.upload_list_gross_name')?.textContent.trim(),
                  id: (tr.querySelector('span.upload_list_gross_id')?.textContent.match(/ID:\\s*(\\S+)/) ?? [])[1] }))
  .filter((r) => r.name === ${JSON.stringify(name)}).map((r) => r.id ?? null)`);

async function uploadImage(tab, base, png, name) {
  const page = `${base}/Dateien/`;
  await tab.navigate(page);
  await requirePage(tab, "input[name=datei]", "upload form");
  // An id already listed under this name is an earlier upload's: the new one must be an id not seen here.
  const before = new Set(await uploadRows(tab, name));
  const { result } = await tab.send("Runtime.evaluate", { expression: "document.querySelector('input[name=datei]')" });
  await tab.send("DOM.setFileInputFiles", { files: [png], objectId: result.objectId });
  // From the submit on, an image may be on LMD whatever happens next.
  posted.uploaded = true;
  await tab.submit(`(() => {
    const form = document.querySelector('input[name=datei]').form;
    form.elements.name.value = ${JSON.stringify(name)};
    form.elements.anmerkung.value = ${JSON.stringify(UPLOAD_DESCRIPTION)};
    form.elements.offen.checked = false;
    form.querySelector('[name=dateiupload]').click();
  })()`, "the image upload");
  // The id is read from a fresh copy of the list; the POST's answer is kept for the error report, as it
  // carries LMD's reason for a refused upload. Right after an upload LMD serves /Dateien/ with the file list
  // and no upload form, so the reload needs the list, not the form.
  const answer = await pageReport(tab);
  await tab.navigate(page);
  await requirePage(tab, "table.upload_list_gross", "upload list");
  const [newest] = await uploadRows(tab, name);
  if (!newest || before.has(newest)) fail(`no new image named ${JSON.stringify(name)} on the upload page after the upload; LMD answered the upload with ${answer}`);
  return newest;
}

async function submitPuzzle(tab, base, form, html) {
  await tab.navigate(`${base}/Raetselportal/Eigene/einstellen.php`);
  await requirePage(tab, "input[name=einstellen]", "puzzle submit form");
  const problem = await tab.evaluate(`(() => {
    const v = ${JSON.stringify({ ...form, html, GERMAN_TEXT, DATE_FIELDS })};
    const f = document.querySelector('input[name=einstellen]').form;
    const el = (name) => f.elements[name] ?? (() => { throw new Error('the submit form has no field ' + name); })();
    const radio = [...f.querySelectorAll('input[name=Sudoku_JaNein]')].find((r) => r.value === v.sudoku);
    if (!radio) return 'the submit form has no Sudoku_JaNein choice ' + v.sudoku;
    radio.checked = true;
    el('name').value = v.title;
    for (const n of v.GERMAN_TEXT) el(n).value = '';
    el('htmlcode_en').value = v.html;
    el('codedescr_en').value = v.codedescr_en;
    el('code').value = v.code;
    if (![...el('dif').options].some((o) => o.value === String(v.difficulty))) return 'the submit form has no difficulty ' + v.difficulty;
    el('dif').value = String(v.difficulty);
    el('frei').value = 'nein';
    for (const n of v.DATE_FIELDS) el(n).value = '';
    const boxes = [...f.querySelectorAll('input[type=checkbox][name^=label_]')];
    const unknown = v.labels.filter((n) => !boxes.some((b) => b.name === 'label_' + n));
    if (unknown.length) return 'the submit form has no label ' + unknown.join(', ');
    for (const b of boxes) b.checked = v.labels.includes(Number(b.name.slice(6)));
    el('freetags').value = v.freetags;
    if (!f.checkValidity()) return 'the submit form is not valid: ' + [...f.elements].filter((e) => !e.validity.valid).map((e) => e.name).join(', ');
    return null;
  })()`);
  if (problem) fail(problem);
  posted.submitted = true;
  await tab.submit("document.querySelector('input[name=einstellen]').click()", "the puzzle submit");
  // Live LMD answers "Create" on einstellen.php itself: "The puzzle has been saved. Edit Puzzle <id> To the
  // puzzle page", with the form shown again, emptied. The id is read from the "To the puzzle page" link (the
  // site menu's own zeigen.php link has no id); a page without the notice, or without exactly one such id,
  // is a refusal.
  const { saved, ids } = await tab.evaluate(`({
    saved: (document.body?.innerText ?? '').includes(${JSON.stringify(SAVED_NOTICE)}),
    ids: [...new Set([...document.querySelectorAll('a[href]')].map((a) => new URL(a.href))
      .filter((u) => u.pathname.endsWith(${JSON.stringify(PUZZLE_PAGE)}) && u.searchParams.get('id'))
      .map((u) => u.searchParams.get('id')))],
  })`);
  const [id] = ids;
  if (!saved || ids.length !== 1 || !/^[0-9A-Z]+$/.test(id ?? "")) fail(`no puzzle id after "Create": ${await pageReport(tab)}`);
  return { id, url: `${base}${PUZZLE_PAGE}?id=${id}` };
}

// Edit mode: the puzzle's edit form, its page HTML replaced and the fields `form` names set; the rest is
// submitted as served, activation included (research note, "Edit form").
async function editPuzzle(tab, base, id, form, html) {
  await tab.navigate(`${base}/Raetselportal/Eigene/einstellen.php?id=${encodeURIComponent(id)}`);
  await requirePage(tab, "input[name=einstellen]", "puzzle edit form");
  // an inactive puzzle's form serves the activation field and no comment (#2982)
  const noComment = await tab.evaluate(`(() => {
    const f = document.querySelector('input[name=einstellen]').form;
    return !f.elements.comment && !!f.elements.frei;
  })()`);
  const problem = await tab.evaluate(`(() => {
    const v = ${JSON.stringify({ form, html, noComment })};
    const f = document.querySelector('input[name=einstellen]').form;
    const el = (name) => f.elements[name] ?? (() => { throw new Error('the edit form has no field ' + name); })();
    el('htmlcode_en').value = v.html;
    if ('title' in v.form) el('name').value = v.form.title;
    if ('code' in v.form) el('code').value = v.form.code;
    if ('codedescr_en' in v.form) el('codedescr_en').value = v.form.codedescr_en;
    if ('freetags' in v.form) el('freetags').value = v.form.freetags;
    if ('comment' in v.form && !v.noComment) el('comment').value = v.form.comment;
    if ('difficulty' in v.form) {
      if (![...el('dif').options].some((o) => o.value === String(v.form.difficulty))) return 'the edit form has no difficulty ' + v.form.difficulty;
      el('dif').value = String(v.form.difficulty);
    }
    if ('labels' in v.form) {
      const boxes = [...f.querySelectorAll('input[type=checkbox][name^=label_]')];
      const unknown = v.form.labels.filter((n) => !boxes.some((b) => b.name === 'label_' + n));
      if (unknown.length) return 'the edit form has no label ' + unknown.join(', ');
      for (const b of boxes) b.checked = v.form.labels.includes(Number(b.name.slice(6)));
    }
    if (!f.checkValidity()) return 'the edit form is not valid: ' + [...f.elements].filter((e) => !e.validity.valid).map((e) => e.name).join(', ');
    return null;
  })()`);
  if (problem) fail(problem);
  posted.submitted = true;
  await tab.submit("document.querySelector('input[name=einstellen]').click()", "the puzzle edit");
  // Live LMD answers on the edit page: "The puzzle has been changed. Edit Puzzle <id> To the puzzle page".
  // Anything else, or a link to another puzzle, is a refusal.
  const { changed, ids } = await tab.evaluate(`({
    changed: (document.body?.innerText ?? '').includes(${JSON.stringify(CHANGED_NOTICE)}),
    ids: [...new Set([...document.querySelectorAll('a[href]')].map((a) => new URL(a.href))
      .filter((u) => u.pathname.endsWith(${JSON.stringify(PUZZLE_PAGE)}) && u.searchParams.get('id'))
      .map((u) => u.searchParams.get('id')))],
  })`);
  const why = !changed ? `the page does not say ${JSON.stringify(CHANGED_NOTICE)}`
    : ids.length !== 1 ? `the page has ${ids.length} puzzle-page links, not one`
    : ids[0] !== id ? `the puzzle-page link is for ${ids[0]}` : null;
  if (why) fail(`no "changed" notice for puzzle ${id} after "Change" (${why}): ${await pageReport(tab)}`);
  return { url: `${base}${PUZZLE_PAGE}?id=${id}`, commentSkipped: noComment };
}

// What reached LMD so far, printed on a failure after the upload.
const posted = { uploaded: false, image_id: null, submitted: false };

async function main() {
  const inputs = readInputs(process.argv.slice(2));
  if (inputs.edit !== undefined) {
    const out = await withTab(inputs.endpoint, inputs.timeoutMs, async (tab) => {
      const imageId = posted.image_id = inputs.imageId ?? (inputs.png && await uploadImage(tab, inputs.base, inputs.png, inputs.slug));
      const html = imageId ? inputs.template.replaceAll(IMAGE_PLACEHOLDER, imageId) : inputs.template;
      const { url, commentSkipped } = await editPuzzle(tab, inputs.base, inputs.edit, inputs.form, html);
      return { puzzle_id: inputs.edit, puzzle_url: url, ...(imageId && { image_id: imageId }), ...(commentSkipped && { comment_posted: false }), html };
    });
    return JSON.stringify(out) + "\n";
  }
  const out = await withTab(inputs.endpoint, inputs.timeoutMs, async (tab) => {
    const imageId = posted.image_id = inputs.imageId ?? await uploadImage(tab, inputs.base, inputs.png, inputs.form.slug);
    const html = inputs.template.replaceAll(IMAGE_PLACEHOLDER, imageId);
    const puzzle = await submitPuzzle(tab, inputs.base, inputs.form, html);
    return { image_id: imageId, puzzle_id: puzzle.id, puzzle_url: puzzle.url, html };
  });
  return JSON.stringify(out) + "\n";
}

// Exits once the line is written: a socket whose peer never acknowledges the close must not hold the process.
const finish = (stream, text, code) => stream.write(text, () => process.exit(code));
main().then((line) => finish(process.stdout, line, 0), (e) => {
  if (e instanceof UsageError) return finish(process.stderr, `lmd_driver: ${e.message}\n`, 2);
  const message = e instanceof DriverError ? e.message : e.stack;
  const report = () => finish(process.stderr, `lmd_driver: ${message}\n`, 1);
  if (!posted.uploaded && !posted.image_id && !posted.submitted) return report();
  process.stdout.write(JSON.stringify({ failed: message, ...posted }) + "\n", report);
});
