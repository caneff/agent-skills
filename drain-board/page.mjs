// The drain board's page: pure functions (sorting, the tab title, rendering) and
// `mount`, the thin DOM wiring. No build step, no framework.

export function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

const NEVER = Number.NEGATIVE_INFINITY;

// What each column sorts by. "Done this drain" sorts by count, not by text.
const KEYS = {
  name: (r) => r.name.toLowerCase(),
  ready: (r) => r.ready ?? NEVER,
  human: (r) => r.human ?? NEVER,
  triage: (r) => (r.triage ? r.triage.total : NEVER),
  drain: (r) => r.view.status,
  bundle: (r) => (r.drain?.bundle ? r.drain.bundle.tickets[0] : NEVER),
  done: (r) => r.view.done.length,
};

// The default order: live drains first, then most ready (unread counts last), then name.
function defaultOrder(a, b) {
  const live = (r) => (r.drain?.state === "running" ? 0 : 1);
  return live(a) - live(b) || (b.ready ?? NEVER) - (a.ready ?? NEVER) || a.name.localeCompare(b.name);
}

export function sortRows(rows, key, direction = "asc") {
  const get = KEYS[key];
  if (!get) return [...rows].sort(defaultOrder);
  const sign = direction === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = get(a), y = get(b);
    return (x < y ? -1 : x > y ? 1 : a.name.localeCompare(b.name)) * sign;
  });
}

// A click on a header: ascending, then descending, then back to the default order.
export function nextSort(sort, key) {
  if (sort.key !== key) return { key, direction: "asc" };
  return sort.direction === "asc" ? { key, direction: "desc" } : { key: null, direction: "asc" };
}

// Quiet: nothing ready, nothing to triage and no recent drain. An unread count is not quiet.
export function isQuiet(row) {
  const recent = row.drain && row.drain.state !== "idle";
  return row.ready === 0 && row.triage?.total === 0 && !recent;
}

export function visibleRows(rows, hideQuiet) {
  return hideQuiet ? rows.filter((r) => !isQuiet(r)) : rows;
}

export function tabTitle(state) {
  const n = state.needs_you.length;
  return n ? `(${n}) drain board` : "drain board";
}

const count = (n) => (n === null || n === undefined ? "…" : String(n));

export function triageCell(triage) {
  if (!triage) return "…";
  const split = `unlabeled ${triage.unlabeled}, needs-triage ${triage["needs-triage"]}, needs-info ${triage["needs-info"]}`;
  return `<span title="${escapeHtml(split)}">${triage.total}</span>`;
}

// The strip's steps, as short labels. The server names the step; deploy and cleanup share merge's.
export const STRIP = [
  ["choose", "choose"], ["build", "build"], ["PR checks", "checks"],
  ["seam", "seam"], ["live gate", "live"], ["merge", "merge"],
];
const LAST = STRIP.length - 1;

const stripIndex = (step) => (["deploy", "cleanup"].includes(step) ? LAST : Math.max(0, STRIP.findIndex(([name]) => name === step)));

// The step as one word: the strip's own label.
export const stepLabel = (step) => (step ? STRIP[stripIndex(step)][1] : "");

export function renderStrip(step, stalled = false) {
  if (!step) return "";
  const index = stripIndex(step);
  const cells = STRIP.map(([, label], i) => `<span class="step${i === index ? " lit" : ""}">${escapeHtml(label)}</span>`).join("");
  return `<div class="strip${stalled ? " stalled" : ""}">${cells}</div>`;
}

// "3m", "1h 05m": a duration in seconds, as short as it reads.
export function formatElapsed(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

const clock = (epoch) => new Date(epoch * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

const ticketRef = (repo, n) => `<span class="ticket" data-repo="${escapeHtml(repo)}" data-n="${n}">#${n}</span>`;
const refs = (list, repo) => list.map((n) => ticketRef(repo, n)).join(" ");

export function renderTicket(t) {
  if (t.error) return `<div class="error">${escapeHtml(t.error)}</div>`;
  const blocked = t.blocked_by.length ? `<div>Blocked by ${t.blocked_by.map((n) => `#${n}`).join(" ")}</div>` : "";
  const last = t.last_comment
    ? `<div class="last"><em>${escapeHtml(t.last_comment.author)}:</em> ${escapeHtml(t.last_comment.excerpt)}</div>`
    : "";
  return (
    `<strong>#${t.number} ${escapeHtml(t.title)}</strong> <span class="muted">${escapeHtml(t.state)}</span>` +
    `<div>${t.labels.map(escapeHtml).join(", ")}</div>${blocked}<p>${escapeHtml(t.excerpt)}</p>${last}`
  );
}

// What Drain all did, one line: which repos started and which wait for memory. A repo
// whose ready count has not arrived is not drained, and the line says so.
export function drainAllMessage(result, rows = []) {
  const name = (path) => rows.find((r) => r.path === path)?.name ?? path;
  const parts = [];
  if (result.started.length) parts.push(`started ${result.started.map(name).join(", ")}`);
  if (result.queued.length) parts.push(`queued ${result.queued.map(name).join(", ")}`);
  for (const r of result.refused) parts.push(`${name(r.repo)} refused: ${r.text}`);
  const unread = rows.filter((r) => r.ready === null || r.ready === undefined).map((r) => r.name);
  if (unread.length) parts.push(`ticket counts not read yet for ${unread.join(", ")}`);
  return parts.length ? parts.join("; ") : "nothing to drain";
}

// The Triage all queue: which repo's session is open and who waits behind it.
export function renderQueue(queue) {
  if (!queue || (!queue.current && !queue.pending.length && !queue.message)) return "";
  const now = queue.current ? `triaging ${escapeHtml(queue.current.name)} (${queue.current.total})` : "no session open";
  const next = queue.pending.length ? `; next: ${queue.pending.map((r) => `${escapeHtml(r.name)} (${r.total})`).join(", ")}` : "";
  const note = queue.message ? `; ${escapeHtml(queue.message)}` : "";
  return `${now}${next}${note}`;
}

export function tabLink(row) {
  return `<a href="#" data-focus="${escapeHtml(row.path)}">${escapeHtml(row.name)}</a>`;
}

const COLUMNS = 8;

const pill = (v) => `<span class="pill ${escapeHtml(v.status)}">${escapeHtml(v.status)}</span>`;

// Drain and Triage appear only when the server says they apply.
function buttons(row, pending) {
  const a = pending ? {} : row.view.actions;
  return (a.drain ? `<button data-drain="${escapeHtml(row.path)}">Drain</button> ` : "") +
    (a.triage ? `<button data-triage="${escapeHtml(row.path)}">Triage</button>` : "");
}

const doneLine = (b, repo) => {
  const pr = b.pr ? `PR <a href="${escapeHtml(b.url)}">#${b.pr}</a> · ` : "";
  const mark = b.outcome === "merged" ? "" : ` <span class="muted">(${b.outcome})</span>`;
  return `<div class="done">${pr}${refs(b.tickets, repo)} ${escapeHtml(b.title)}${mark}</div>`;
};

// A row is one line; `open` adds the detail line under it. `pending` is the word of a press the
// server has not settled ("starting…"): it stands in for the status pill and the buttons.
export function renderRow(row, open = false, pending = null) {
  const v = row.view;
  const live = ["running", "stalled", "unknown"].includes(v.status);
  const flight = v.bundle ? `${refs(v.bundle.tickets, row.path)} ${escapeHtml(v.bundle.title)}` : "";
  const elapsed = live && v.started ? `<span data-since="${v.started}">${formatElapsed(Date.now() / 1000 - v.started)}</span>` : "";
  const queued = row.queued ? ` <span class="muted">(${row.queued})</span>` : "";
  const step = v.step ? ` <span class="muted">${escapeHtml(stepLabel(v.step))}</span>` : "";
  const first =
    `<tr class="row${open ? " open" : ""}" data-repo="${escapeHtml(row.name)}" data-path="${escapeHtml(row.path)}"><td>${tabLink(row)}</td>` +
    `<td>${count(row.ready)}</td><td>${count(row.human)}</td><td>${triageCell(row.triage)}</td>` +
    `<td>${pending ? `<span class="pill pending">${escapeHtml(pending)}</span>` : pill(v)}${queued}${step}</td><td class="flight">${flight}</td><td>${elapsed}</td><td>${v.done.length || ""}</td></tr>`;
  if (!open) return first;
  const times = [v.started ? `started ${clock(v.started)}` : "", v.last_line ? `last line ${clock(v.last_line)}` : ""].filter(Boolean).join(" · ");
  const why = v.why ? `<div class="why${v.status === "stalled" ? " stalled" : ""}">${escapeHtml(v.why)}</div>` : "";
  const detail =
    renderStrip(v.step, v.status === "stalled") + why + (times ? `<div class="muted">${times}</div>` : "") +
    v.done.map((b) => doneLine(b, row.path)).join("") + `<div>${buttons(row, pending)}</div>`;
  return `${first}<tr class="detail" data-detail="${escapeHtml(row.path)}"><td colspan="${COLUMNS}">${detail}</td></tr>`;
}

// URL ends as `URL` in board_state.py does. The reason's text with each http(s) URL one link to the whole URL; the rest escaped.
export function linkifyReason(text) {
  const parts = String(text ?? "").split(/(https?:\/\/[^\s`)]*[^\s`).,;:!?])/);
  return parts.map((part, i) => (i % 2 ? `<a href="${escapeHtml(part)}">${escapeHtml(part)}</a>` : escapeHtml(part))).join("");
}

const link = (path) => `<a href="/api/file?path=${encodeURIComponent(path)}">${escapeHtml(path)}</a>`;

export function renderCard(card) {
  const lines = ["merge", "deploy", "cleanup"]
    .filter((k) => card[k])
    .map((k) => `<code data-line="${k}">${escapeHtml(card[k])}</code>`)
    .join("");
  const files = card.links.length ? `<div>${card.links.map(link).join(" ")}</div>` : "";
  const what = card.kind === "failed" ? "failed drain" : `handed ${refs(card.tickets, card.repo)}`;
  return (
    `<div class="card ${card.kind === "failed" ? "failed" : ""}" data-kind="${card.kind}">` +
    `<strong>${escapeHtml(card.repo_name)}</strong> ${what}: ${linkifyReason(card.reason)}${lines}${files}</div>`
  );
}

// "counts from 2 min ago" for counts read from the saved file; "" once fresh counts are in.
export function countsAgeNote(savedAt, nowSeconds) {
  if (savedAt === null || savedAt === undefined) return "";
  const s = Math.max(0, nowSeconds - savedAt);
  const age = s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 129600 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} days`;
  return `counts from ${age} ago`;
}

// localStorage throws on an opaque origin; no storage then means the toggle is not remembered.
function browserStorage(doc) {
  try {
    return doc.defaultView?.localStorage;
  } catch {
    return undefined;
  }
}

const QUIET_KEY = "drain-board.hide-quiet";

const RETRY_MS = 3000;
// A press the server accepted but whose drain never shows in the state is given up after this.
const PENDING_MS = 20000;

// A row's html with the ticking elapsed text removed: two renders that differ only by the clock are the same row.
const stable = (html) => html.replace(/(data-since="[^"]*">)[^<]*/g, "$1");

// `fetchFn` reads a hovercard's ticket. `EventSourceCtor` is the browser's EventSource, which a test
// stubs: a stream the browser gave up on (readyState CLOSED) is reopened after `RETRY_MS`; one it
// is still retrying is left alone.
export function mount(doc, fetchFn, { EventSourceCtor = globalThis.EventSource, setTimer = setTimeout, storage = browserStorage(doc), setTick = (f) => setInterval(f, 1000).unref?.() } = {}) {
  const expanded = new Set();
  const pending = new Map(); // repo path -> { text, settled }: a press awaiting the state
  const rowData = new Map(); // repo path -> the row's data as last received, to find what changed
  const shownHtml = new Map(); // repo path -> the html in the table now
  let order = null; // repo paths in display order: set on load and a header click, kept across updates
  let flashing = new Set();
  let state = null, sort = { key: null, direction: "asc" };
  let hideQuiet = storage?.getItem(QUIET_KEY) === "1";
  const toggle = doc.querySelector("#hide-quiet");
  if (toggle) toggle.checked = hideQuiet;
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
    tbody.querySelectorAll("tr.flash").forEach((tr) => flashing.has(tr.dataset.path ?? tr.dataset.repo) || tr.classList.remove("flash"));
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
    // Move a row only when it is out of place.
    let prev = null;
    for (const r of rows) {
      for (const tr of group(r.path)) {
        const want = prev ? prev.nextElementSibling : tbody.firstElementChild;
        if (want !== tr) tbody.insertBefore(tr, want);
        prev = tr;
      }
    }
    flashing = new Set();
  };
  const render = () => {
    if (!state) return;
    doc.title = tabTitle(state);
    doc.querySelector("#needs-you").innerHTML = state.needs_you.length
      ? "<h2>Needs you</h2>" + state.needs_you.map(renderCard).join("")
      : "";
    const saved = state.rows.map((r) => r.counts_saved_at).filter((t) => t !== null && t !== undefined);
    const note = countsAgeNote(saved.length ? Math.min(...saved) : null, Date.now() / 1000);
    const ageEl = doc.querySelector("#counts-age");
    if (ageEl) {
      ageEl.textContent = note;
      ageEl.hidden = !note;
    }
    const queue = doc.querySelector("#triage-queue");
    if (queue) queue.innerHTML = renderQueue(state.triage_queue);
    order = placed(state.rows).map((r) => r.path);
    const byPath = new Map(state.rows.map((r) => [r.path, r]));
    syncRows(visibleRows(order.map((p) => byPath.get(p)), hideQuiet));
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
        // The drain shows in the state: the press has landed.
        if (["running", "queued"].includes(r.view.status)) pending.delete(r.path);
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
  // A control POST with the page's token; resolves to the server's answer text.
  const send = async (url, repo) => {
    const response = await fetchFn(url, {
      method: "POST",
      headers: { "X-Board-Token": doc.querySelector('meta[name="board-token"]').content, "Content-Type": "application/json" },
      body: JSON.stringify({ repo }),
    });
    return { ok: response.ok !== false, text: await response.text() };
  };
  const say = (text) => {
    doc.querySelector("#action-message").textContent = text;
  };
  const attempt = async (url, repo) => {
    try {
      return await send(url, repo);
    } catch {
      return { ok: false, text: "could not reach the board" };
    }
  };
  // A press shows its pending word at once. A refusal or a network error puts the row back and says
  // why. An accepted Drain keeps the word until the state shows the drain, or PENDING_MS passes.
  const post = async (url, repo, word = "starting…", keepUntilState = false) => {
    const mine = { text: word };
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
  toggle?.addEventListener("change", () => {
    hideQuiet = toggle.checked;
    storage?.setItem(QUIET_KEY, hideQuiet ? "1" : "0");
    render();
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
