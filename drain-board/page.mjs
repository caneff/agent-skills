// The drain board's page: `mount`, the thin DOM wiring over render.mjs's pure functions.
import { COLUMNS, countsAgeNote, drainAllMessage, formatElapsed, nextSort, renderCard, renderCores, renderIdle, renderMemory, renderQueue, renderRow, rowTone, renderSummary, renderTicket, sortRows, stable, tableRows, tabTitle } from "./render.mjs";

const RETRY_MS = 3000;
// A press the server accepted but whose drain never shows in the state is given up after this.
const PENDING_MS = 20000;

// `fetchFn` reads a hovercard's ticket. `writeClipboard` is what a Copy button calls.
// `EventSourceCtor` is the browser's EventSource, which a test
// stubs: a stream the browser gave up on (readyState CLOSED) is reopened after `RETRY_MS`; one it
// is still retrying is left alone.
export function mount(doc, fetchFn, { EventSourceCtor = globalThis.EventSource, writeClipboard = (text) => globalThis.navigator.clipboard.writeText(text), setTimer = setTimeout, setTick = (f) => setInterval(f, 1000).unref?.() } = {}) {
  const expanded = new Set();
  // repo path -> { text, before }: a press awaiting the state, and the row's status when pressed
  const pending = new Map();
  const rowData = new Map(); // repo path -> the row as last received, to find what changed
  const shownHtml = new Map(); // repo path -> the html in the table now
  let order = null; // repo paths as displayed: set on load and a header click, kept across updates
  let flashing = new Set();
  let state = null, sort = { key: null, direction: "asc" };
  let filter = null, idleOpen = false, idleHtml = null;
  // Sorted on load and on a header click; an update keeps each row where it is, drops repos that
  // went and puts new ones last.
  const placed = (rows) => {
    if (!order) return sortRows(rows, sort.key, sort.direction);
    const byPath = new Map(rows.map((r) => [r.path, r]));
    const kept = order.filter((p) => byPath.has(p)).map((p) => byPath.get(p));
    return [...kept, ...rows.filter((r) => !order.includes(r.path))];
  };
  // Update the table in place: only a row whose html changed is replaced, so hovercards,
  // selections and scroll position survive; rows are moved only when out of order.
  const syncRows = (rows) => {
    const tbody = doc.querySelector("#repos tbody");
    const group = (path) => [...tbody.children].filter((tr) => tr.dataset.path === path || tr.dataset.detail === path);
    const wanted = new Set(rows.map((r) => r.path));
    for (const path of [...shownHtml.keys()]) {
      if (wanted.has(path)) continue;
      group(path).forEach((tr) => tr.remove());
      shownHtml.delete(path);
    }
    tbody.querySelectorAll("tr.flash").forEach((tr) => flashing.has(tr.dataset.path) || tr.classList.remove("flash"));
    for (const r of rows) {
      const html = renderRow(r, expanded.has(r.path), pending.get(r.path)?.text ?? null);
      const old = group(r.path);
      if (!old.length || stable(shownHtml.get(r.path)) !== stable(html)) {
        const holder = doc.createElement("tbody");
        holder.innerHTML = html;
        const fresh = [...holder.children];
        if (flashing.has(r.path)) fresh[0].classList.add("flash");
        if (old.length) {
          old[0].replaceWith(...fresh);
          old.slice(1).forEach((tr) => tr.remove());
        } else tbody.append(...fresh);
        shownHtml.set(r.path, html);
      }
    }
    // The "quiet" separator is not a row of any repo: out while rows move, back before the trailing
    // run of quiet rows when something above it is not quiet.
    tbody.querySelector("tr.sep")?.remove();
    // Move a row only when it is out of place.
    let prev = null;
    for (const r of rows) {
      for (const tr of group(r.path)) {
        const want = prev ? prev.nextElementSibling : tbody.firstElementChild;
        if (want !== tr) tbody.insertBefore(tr, want);
        prev = tr;
      }
    }
    let tail = rows.length;
    while (tail > 0 && rowTone(rows[tail - 1].view) === "quiet") tail--;
    if (tail > 0 && tail < rows.length) {
      const sep = doc.createElement("tbody");
      sep.innerHTML = `<tr class="sep"><td colspan="${COLUMNS}">quiet</td></tr>`;
      tbody.insertBefore(sep.firstElementChild, group(rows[tail].path)[0]);
    }
    flashing = new Set();
  };
  // A board served on the view host carries no token: the page reads, and has no action controls.
  const viewOnly = () => !doc.querySelector('meta[name="board-token"]')?.content;
  // The view host's own page also carries a token good for Clear all alone, so that one control stays.
  const viewToken = () => doc.querySelector('meta[name="view-token"]')?.content;
  const ACTION_CONTROLS = "#toolbar button, button[data-drain], button[data-triage], button[data-dismiss]";
  const openCards = new Set(); // keys of the Needs-you cards the phone shows whole
  // Draw the state, then take the action controls off a view-only page.
  const render = () => {
    if (!state) return;
    drawState();
    if (viewOnly()) {
      doc.querySelectorAll(ACTION_CONTROLS).forEach((el) => el.remove());
      if (!viewToken()) doc.querySelectorAll("#clear-all").forEach((el) => el.remove());
    }
  };
  const drawState = () => {
    doc.title = tabTitle(state);
    doc.querySelector("#needs-you").innerHTML = state.needs_you.length
      ? `<h2>Needs you · ${state.needs_you.length} <button id="clear-all">Clear all</button></h2><div class="ny">${state.needs_you.map((c) => renderCard(c, undefined, openCards.has(c.key))).join("")}</div>`
      : "";
    const saved = state.rows.map((r) => r.counts_saved_at).filter((t) => t !== null && t !== undefined);
    const note = countsAgeNote(saved.length ? Math.min(...saved) : null, Date.now() / 1000);
    const ageEl = doc.querySelector("#counts-age");
    if (ageEl) {
      ageEl.textContent = note;
      ageEl.hidden = !note;
    }
    const hold = doc.querySelector("#drain-hold");
    if (hold) hold.textContent = state.drain_hold ?? "";
    const queue = doc.querySelector("#triage-queue");
    if (queue) queue.innerHTML = renderQueue(state.triage_queue);
    doc.querySelector("#summary").innerHTML = renderSummary(state.summary, filter);
    const memory = doc.querySelector("#memory");
    if (memory) memory.innerHTML = renderMemory(state.summary.memory);
    const cores = doc.querySelector("#cores");
    if (cores) cores.innerHTML = renderCores(state.summary.cores);
    const nextTriage = state.triage_queue?.pending?.[0];
    const nextButton = doc.querySelector("#triage-next");
    if (nextButton) {
      nextButton.hidden = !nextTriage;
      nextButton.textContent = nextTriage ? `Next triage: ${nextTriage.name}` : "Next triage";
    }
    // `order` holds every repo, idle ones too, so a row moving between the table and the footer
    // leaves the others where they are.
    order = placed(state.rows).map((r) => r.path);
    const byPath = new Map(state.rows.map((r) => [r.path, r]));
    syncRows(tableRows(order.map((p) => byPath.get(p)), filter));
    // The footer is replaced only when it changed, so an expanded one stays open.
    const idle = filter ? "" : renderIdle(state.rows, idleOpen);
    if (idle !== idleHtml) {
      doc.querySelector("#idle-footer").innerHTML = idle;
      idleHtml = idle;
    }
    // Only the collapsed row's count cells grey; the detail row carries no data-repo.
    const onSaved = new Set(state.rows.filter((r) => r.counts_saved_at != null).map((r) => r.name));
    doc.querySelectorAll("#repos tbody tr[data-repo]").forEach((tr) => tr.classList.toggle("saved-counts", onSaved.has(tr.dataset.repo)));
  };
  // The server puts the first state in the page, so the first paint needs no request.
  const first = doc.querySelector("#first-state")?.textContent;
  if (first && first.trim() && !first.includes("__BOARD_STATE__")) {
    state = JSON.parse(first);
    state.rows.forEach((r) => rowData.set(r.path, JSON.stringify(r)));
    render();
  }
  doc.querySelectorAll("th[data-sort]").forEach((th) =>
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      sort = nextSort(sort, key);
      order = null;
      render();
    }),
  );
  const connect = () => {
    const source = new EventSourceCtor("/api/events");
    source.onmessage = (event) => {
      state = JSON.parse(event.data);
      for (const r of state.rows) {
        const json = JSON.stringify(r);
        if (rowData.has(r.path) && rowData.get(r.path) !== json) flashing.add(r.path);
        rowData.set(r.path, json);
        // A failure that was already there when the button was pressed is not the press's answer.
        const press = pending.get(r.path);
        const newlyFailed = r.view.status === "failed" && press?.before !== "failed";
        if (press && (r.view.live || newlyFailed)) pending.delete(r.path);
      }
      render();
    };
    source.onerror = () => {
      if (source.readyState === 2) {
        source.close();
        setTimer(connect, RETRY_MS);
      }
    };
    return source;
  };
  // A control POST with the page's token; resolves to `{ ok, text }`, the server's answer.
  const send = async (url, repo, extra = {}) => {
    const response = await fetchFn(url, {
      method: "POST",
      headers: { ...(viewOnly() ? { "X-View-Token": viewToken() } : { "X-Board-Token": doc.querySelector('meta[name="board-token"]').content }), "Content-Type": "application/json" },
      body: JSON.stringify({ repo, ...extra }),
    });
    return { ok: response.ok, text: await response.text() };
  };
  const say = (text) => {
    const el = doc.querySelector("#action-message");
    el.textContent = text;
    el.title = text; // the line is cut at the window's edge; the whole text is its tooltip
  };
  const attempt = async (url, repo, extra) => {
    try {
      return await send(url, repo, extra);
    } catch {
      return { ok: false, text: "could not reach the board" };
    }
  };
  // A press shows `word` at once; null for one that only opens a tab, which says nothing. A refusal
  // or a network error puts the row back and says why. An accepted Drain keeps the word until the
  // state shows the drain, or PENDING_MS passes.
  const post = async (url, repo, word, keepUntilState = false) => {
    if (viewOnly()) return; // a view-only page sends nothing
    const mine = { text: word, before: state?.rows.find((r) => r.path === repo)?.view.status };
    const marked = repo !== undefined && word !== null;
    if (marked) {
      pending.set(repo, mine);
      render();
    }
    if (word !== null) say(word);
    const answer = await attempt(url, repo);
    if (marked && pending.get(repo) === mine) {
      if (answer.ok && keepUntilState) {
        setTimer(() => {
          if (pending.get(repo) !== mine) return;
          pending.delete(repo);
          render();
          say(`no drain showed up for ${repo} after ${PENDING_MS / 1000} s`);
        }, PENDING_MS);
      } else pending.delete(repo);
      render();
    }
    say(answer.text);
  };
  // The elapsed times tick here, between updates.
  setTick(() => {
    const now = Date.now() / 1000;
    doc.querySelectorAll("[data-since]").forEach((el) => {
      el.textContent = formatElapsed(now - Number(el.dataset.since));
    });
  });
  doc.querySelector("#repos tbody").addEventListener("click", async (event) => {
    const button = event.target.closest?.("button[data-drain]");
    if (button) return post("/api/drain", button.dataset.drain, "starting…", true);
    const triage = event.target.closest?.("button[data-triage]");
    if (triage) return post("/api/triage", triage.dataset.triage, "opening…");
    const tab = event.target.closest?.("a[data-focus]");
    if (tab) {
      event.preventDefault();
      return post("/api/focus", tab.dataset.focus, null);
    }
    if (event.target.closest?.("a, button, .ticket")) return;
    const path = event.target.closest?.("tr.row")?.dataset.path;
    if (path === undefined) return;
    if (!expanded.delete(path)) expanded.add(path);
    render();
  });
  // A dismissal shows at once; the server's next state agrees, since it wrote the file first.
  doc.querySelector("#needs-you").addEventListener("click", async (event) => {
    const copy = event.target.closest?.("button[data-copy]");
    if (copy) {
      try {
        await writeClipboard(copy.dataset.line);
        say(`copied the ${copy.dataset.copy} line`);
      } catch {
        say("could not copy to the clipboard");
      }
      return;
    }
    const one = event.target.closest?.("button[data-dismiss]");
    const all = event.target.closest?.("#clear-all");
    if (!one && !all) {
      if (event.target.closest?.("a, button")) return;
      const key = event.target.closest?.(".card")?.dataset.key;
      if (key === undefined) return;
      if (!openCards.delete(key)) openCards.add(key);
      return render();
    }
    if (viewOnly() && !all) return; // the view host takes Clear all only
    const answer = await (one ? attempt("/api/dismiss", undefined, { key: one.dataset.dismiss }) : attempt("/api/dismiss-all", undefined, { keys: state.needs_you.map((c) => c.key) }));
    if (!answer.ok) return say(answer.text);
    state.needs_you = one ? state.needs_you.filter((c) => c.key !== one.dataset.dismiss) : [];
    render();
  });
  doc.querySelector("#triage-all")?.addEventListener("click", () => post("/api/triage-all", undefined, "starting triage…"));
  doc.querySelector("#triage-next")?.addEventListener("click", () => post("/api/triage-next", undefined, "moving on…"));
  doc.querySelector("#drain-all")?.addEventListener("click", async () => {
    say("starting…");
    const answer = await attempt("/api/drain-all");
    let message = answer.text;
    if (answer.ok) {
      try {
        message = drainAllMessage(JSON.parse(answer.text), state?.rows);
      } catch {}
    }
    say(message);
  });
  doc.querySelector("#summary").addEventListener("click", (event) => {
    const a = event.target.closest?.("a[data-filter]");
    if (!a) return;
    event.preventDefault();
    filter = filter === a.dataset.filter ? null : a.dataset.filter;
    render();
  });
  doc.querySelector("#idle-footer").addEventListener("click", (event) => {
    const tab = event.target.closest?.("a[data-focus]");
    if (tab) {
      event.preventDefault();
      return post("/api/focus", tab.dataset.focus, null);
    }
    if (event.target.closest?.("summary")) {
      idleOpen = !idleOpen;
      // The browser has opened or closed it: the footer already shows that.
      idleHtml = renderIdle(state.rows, idleOpen);
    }
  });
  const card = doc.querySelector("#hovercard");
  doc.addEventListener("mouseover", async (event) => {
    const el = event.target.closest?.(".ticket");
    if (!el || !card) return;
    card.hidden = false;
    card.innerHTML = '<span class="muted">loading…</span>';
    const query = `repo=${encodeURIComponent(el.dataset.repo)}&number=${el.dataset.n}`;
    let body;
    try {
      body = await (await fetchFn(`/api/ticket?${query}`)).json();
    } catch {
      body = { error: "could not reach the board" };
    }
    if (card.hidden) return;
    card.innerHTML = renderTicket(body);
    const box = el.getBoundingClientRect();
    card.style.left = `${box.left}px`;
    card.style.top = `${box.bottom + 4}px`;
  });
  doc.addEventListener("mouseout", (event) => {
    if (card && event.target.closest?.(".ticket")) card.hidden = true;
  });
  return { source: connect() };
}
