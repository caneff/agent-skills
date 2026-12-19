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

// The default order: the server's rank (needs you or stalled, running, queued, the rest), then most ready (unread counts last), then name.
function defaultOrder(a, b) {
  return a.view.rank - b.view.rank || (b.ready ?? NEVER) - (a.ready ?? NEVER) || a.name.localeCompare(b.name);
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

// The rows the summary's counts filter to: one state, or the repos that merged today.
const FILTERS = {
  running: (r) => r.view.status === "running",
  queued: (r) => r.view.status === "queued",
  stalled: (r) => r.view.status === "stalled",
  unknown: (r) => r.view.status === "unknown",
  merged: (r) => r.view.merged_today > 0,
};

// The table's rows: not the idle ones (they fold into the footer), and only those the active count filter keeps.
export function tableRows(rows, filter) {
  const keep = FILTERS[filter];
  return keep ? rows.filter(keep) : rows.filter((r) => !r.view.idle);
}

// The summary line. Each count is a link that filters the table; memory shows "?" when job-run gave none.
export function renderSummary(summary, filter = null) {
  const part = (key, n, label) => `<a href="#" data-filter="${key}"${filter === key ? ' class="on"' : ""}>${n} ${label}</a>`;
  const memory = summary.memory
    ? `memory ${(summary.memory.used / 1024).toFixed(1)}/${(summary.memory.total / 1024).toFixed(1)} G`
    : "memory ?";
  return [
    part("running", summary.running, "running"),
    part("queued", summary.queued, "queued"),
    part("stalled", summary.stalled, "stalled"),
    ...(summary.unknown ? [part("unknown", summary.unknown, "unknown")] : []),
    part("merged", summary.merged_today, "merged today"),
    memory,
  ].join(" · ");
}

// The folded line for repos with no drain and nothing for Chris, and the list it expands to.
export function renderIdle(rows, open = false) {
  const idle = rows.filter((r) => r.view.idle);
  if (!idle.length) return "";
  const names = idle.map((r) => r.name);
  const head = `${idle.length} idle: ${names.slice(0, 3).join(", ")}${names.length > 3 ? ", …" : ""}`;
  return `<details id="idle"${open ? " open" : ""}><summary>${escapeHtml(head)}</summary>${idle.map((r) => `<div>${tabLink(r)}</div>`).join("")}</details>`;
}

export function tabTitle(state) {
  const n = state.needs_you.length;
  return n ? `(${n}) drain board` : "drain board";
}

const count = (n) => (n === null || n === undefined ? "…" : String(n));

// A number linked to the repo's open issues with that label (GitHub's own list); plain until the repo's GitHub name is known.
const SEARCH = {
  ready: "label:ready-for-agent",
  human: "label:ready-for-human",
  triage: "(no:label OR label:needs-triage OR label:needs-info)",
};
export function issuesLink(slug, kind, inner) {
  if (!slug || inner === "…") return inner;
  const q = encodeURIComponent(`is:issue is:open ${SEARCH[kind]}`);
  return `<a href="https://github.com/${escapeHtml(slug)}/issues?q=${q}">${inner}</a>`;
}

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
function buttons(row) {
  const a = row.view.actions;
  return (a.drain ? `<button data-drain="${escapeHtml(row.path)}">Drain</button> ` : "") +
    (a.triage ? `<button data-triage="${escapeHtml(row.path)}">Triage</button>` : "");
}

const doneLine = (b, repo) => {
  const pr = b.pr ? `PR <a href="${escapeHtml(b.url)}">#${b.pr}</a> · ` : "";
  const mark = b.outcome === "merged" ? "" : ` <span class="muted">(${b.outcome})</span>`;
  return `<div class="done">${pr}${refs(b.tickets, repo)} ${escapeHtml(b.title)}${mark}</div>`;
};

// A row is one line; `open` adds the detail line under it.
export function renderRow(row, open = false) {
  const v = row.view;
  const live = ["running", "stalled", "unknown"].includes(v.status);
  const flight = v.bundle ? `${refs(v.bundle.tickets, row.path)} ${escapeHtml(v.bundle.title)}` : "";
  const elapsed = live && v.started ? `<span data-since="${v.started}">${formatElapsed(Date.now() / 1000 - v.started)}</span>` : "";
  const queued = row.queued ? ` <span class="muted">(${row.queued})</span>` : "";
  const step = v.step ? ` <span class="muted">${escapeHtml(stepLabel(v.step))}</span>` : "";
  const first =
    `<tr class="row${open ? " open" : ""}" data-repo="${escapeHtml(row.name)}" data-path="${escapeHtml(row.path)}"><td>${tabLink(row)}</td>` +
    `<td>${issuesLink(row.slug, "ready", count(row.ready))}</td><td>${issuesLink(row.slug, "human", count(row.human))}</td><td>${issuesLink(row.slug, "triage", triageCell(row.triage))}</td>` +
    `<td>${pill(v)}${queued}${step}</td><td class="flight">${flight}</td><td>${elapsed}</td><td>${v.done.length || ""}</td></tr>`;
  if (!open) return first;
  const times = [v.started ? `started ${clock(v.started)}` : "", v.last_line ? `last line ${clock(v.last_line)}` : ""].filter(Boolean).join(" · ");
  const why = v.why ? `<div class="why${v.status === "stalled" ? " stalled" : ""}">${escapeHtml(v.why)}</div>` : "";
  const detail =
    renderStrip(v.step, v.status === "stalled") + why + (times ? `<div class="muted">${times}</div>` : "") +
    v.done.map((b) => doneLine(b, row.path)).join("") + `<div>${buttons(row)}</div>`;
  return `${first}<tr class="detail" data-detail="${escapeHtml(row.path)}"><td colspan="${COLUMNS}">${detail}</td></tr>`;
}

// The reason as text: a pull request's URL is its number, any other URL the word "link" (still one link
// to the whole URL), and the `! command` lines the card prints below are left out. URL ends as `URL` in board_state.py does.
export function linkifyReason(text) {
  const bare = String(text ?? "").replace(/`! [^`]+`/g, " ").replace(/\s+/g, " ").trim().replace(/(\s+then)+$/, "").replace(/[:\s]+$/, "");
  const parts = bare.split(/(https?:\/\/[^\s`)]*[^\s`).,;:!?])/);
  const label = (url) => url.match(/\/pull\/(\d+)/)?.[1] ? `PR #${url.match(/\/pull\/(\d+)/)[1]}` : "link";
  return parts.map((part, i) => (i % 2 ? `<a href="${escapeHtml(part)}">${escapeHtml(label(part))}</a>` : escapeHtml(part))).join("");
}

const link = (path) => `<a href="/api/file?path=${encodeURIComponent(path)}">${escapeHtml(path)}</a>`;

// "<repo> · PR #9 (#5 #6) · <reason> · 3h 05m": the PR number is the link; a card with no PR leaves that part out.
export function renderCard(card, nowSeconds = Date.now() / 1000) {
  const lines = ["merge", "deploy", "cleanup"]
    .filter((k) => card[k])
    .map((k) => `<code data-line="${k}">${escapeHtml(card[k])}</code>`)
    .join("");
  const files = card.links.length ? `<div>${card.links.map(link).join(" ")}</div>` : "";
  const tickets = card.tickets.length ? `(${refs(card.tickets, card.repo)})` : "";
  const pr = card.pr ? `<a class="pr" href="${escapeHtml(card.pr.url)}">PR #${card.pr.number}</a>` : "";
  const what = card.kind === "failed" ? "failed drain" : [pr, tickets].filter(Boolean).join(" ");
  const age = card.at ? formatElapsed(nowSeconds - card.at) : "";
  const head = [`<strong>${escapeHtml(card.repo_name)}</strong>`, what, linkifyReason(card.reason), age && `<span class="muted">${age}</span>`].filter(Boolean).join(" · ");
  return `<div class="card ${card.kind === "failed" ? "failed" : ""}" data-kind="${card.kind}">${head}${lines}${files}</div>`;
}

// "counts from 2 min ago" for counts read from the saved file; "" once fresh counts are in.
export function countsAgeNote(savedAt, nowSeconds) {
  if (savedAt === null || savedAt === undefined) return "";
  const s = Math.max(0, nowSeconds - savedAt);
  const age = s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 129600 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} days`;
  return `counts from ${age} ago`;
}

const RETRY_MS = 3000;

// `fetchFn` reads a hovercard's ticket. `EventSourceCtor` is the browser's EventSource, which a test
// stubs: a stream the browser gave up on (readyState CLOSED) is reopened after `RETRY_MS`; one it
// is still retrying is left alone.
export function mount(doc, fetchFn, { EventSourceCtor = globalThis.EventSource, setTimer = setTimeout, setTick = (f) => setInterval(f, 1000).unref?.() } = {}) {
  const expanded = new Set();
  let state = null, sort = { key: null, direction: "asc" };
  let filter = null, idleOpen = false;
  const render = () => {
    if (!state) return;
    doc.title = tabTitle(state);
    doc.querySelector("#needs-you").innerHTML = state.needs_you.length
      ? "<h2>Needs you</h2>" + state.needs_you.map((c) => renderCard(c)).join("")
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
    doc.querySelector("#summary").innerHTML = renderSummary(state.summary, filter);
    const nextTriage = state.triage_queue?.pending?.[0];
    const nextButton = doc.querySelector("#triage-next");
    if (nextButton) {
      nextButton.hidden = !nextTriage;
      nextButton.textContent = nextTriage ? `Next triage: ${nextTriage.name}` : "Next triage";
    }
    doc.querySelector("#idle-footer").innerHTML = filter ? "" : renderIdle(state.rows, idleOpen);
    doc.querySelector("#repos tbody").innerHTML = sortRows(tableRows(state.rows, filter), sort.key, sort.direction).map((r) => renderRow(r, expanded.has(r.path))).join("");
    // Only the collapsed row's count cells grey; the detail row carries no data-repo.
    const onSaved = new Set(state.rows.filter((r) => r.counts_saved_at != null).map((r) => r.name));
    doc.querySelectorAll("#repos tbody tr[data-repo]").forEach((tr) => tr.classList.toggle("saved-counts", onSaved.has(tr.dataset.repo)));
  };
  // The server puts the first state in the page, so the first paint needs no request.
  const first = doc.querySelector("#first-state")?.textContent;
  if (first && first.trim() && !first.includes("__BOARD_STATE__")) {
    state = JSON.parse(first);
    render();
  }
  doc.querySelectorAll("th[data-sort]").forEach((th) =>
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      sort = nextSort(sort, key);
      render();
    }),
  );
  const connect = () => {
    const source = new EventSourceCtor("/api/events");
    source.onmessage = (event) => {
      state = JSON.parse(event.data);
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
    return response.text();
  };
  const say = (text) => {
    doc.querySelector("#action-message").textContent = text;
  };
  const post = async (url, repo) => say(await send(url, repo));
  // The elapsed times tick here, between updates.
  setTick(() => {
    const now = Date.now() / 1000;
    doc.querySelectorAll("[data-since]").forEach((el) => {
      el.textContent = formatElapsed(now - Number(el.dataset.since));
    });
  });
  doc.querySelector("#repos tbody").addEventListener("click", async (event) => {
    const button = event.target.closest?.("button[data-drain]");
    if (button) return post("/api/drain", button.dataset.drain);
    const triage = event.target.closest?.("button[data-triage]");
    if (triage) return post("/api/triage", triage.dataset.triage);
    const tab = event.target.closest?.("a[data-focus]");
    if (tab) {
      event.preventDefault();
      return post("/api/focus", tab.dataset.focus);
    }
    if (event.target.closest?.("a, button, .ticket")) return;
    const path = event.target.closest?.("tr.row")?.dataset.path;
    if (path === undefined) return;
    if (!expanded.delete(path)) expanded.add(path);
    render();
  });
  doc.querySelector("#triage-all")?.addEventListener("click", () => post("/api/triage-all"));
  doc.querySelector("#triage-next")?.addEventListener("click", () => post("/api/triage-next"));
  doc.querySelector("#drain-all")?.addEventListener("click", async () => {
    const text = await send("/api/drain-all");
    let message = text;
    try {
      message = drainAllMessage(JSON.parse(text), state?.rows);
    } catch {}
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
      return post("/api/focus", tab.dataset.focus);
    }
    if (event.target.closest?.("summary")) idleOpen = !idleOpen;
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
