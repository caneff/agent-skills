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
  drain: (r) => (r.drain ? r.drain.label : ""),
  bundle: (r) => (r.drain?.bundle ? r.drain.bundle.tickets[0] : NEVER),
  done: (r) => (r.drain ? r.drain.done.length : 0),
};

export function sortRows(rows, key, direction = "asc") {
  const get = KEYS[key];
  if (!get) return [...rows];
  const sign = direction === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = get(a), y = get(b);
    return (x < y ? -1 : x > y ? 1 : a.name.localeCompare(b.name)) * sign;
  });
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

const refs = (list) => list.map((n) => `#${n}`).join(" ");

export function drainButton(row) {
  const live = row.drain?.state === "running";
  return `<button data-drain="${escapeHtml(row.path)}"${live ? " disabled" : ""}>Drain</button>`;
}

export function renderRow(row) {
  const d = row.drain;
  const drain = d ? `<span class="${escapeHtml(d.state)}">${escapeHtml(d.label)}</span>` : '<span class="muted">no drain</span>';
  const flight = d?.bundle ? `${escapeHtml(refs(d.bundle.tickets))} ${escapeHtml(d.bundle.title)}` : "";
  const done = d && d.done.length ? `${d.done.length}: ${escapeHtml(refs(d.done))}` : "";
  return (
    `<tr data-repo="${escapeHtml(row.name)}"><td>${escapeHtml(row.name)}</td>` +
    `<td>${count(row.ready)}</td><td>${count(row.human)}</td><td>${triageCell(row.triage)}</td>` +
    `<td>${drain}</td><td>${flight}</td><td>${done}</td><td>${drainButton(row)}</td></tr>`
  );
}

const link = (path) => `<a href="/api/file?path=${encodeURIComponent(path)}">${escapeHtml(path)}</a>`;

export function renderCard(card) {
  const lines = ["merge", "deploy", "cleanup"]
    .filter((k) => card[k])
    .map((k) => `<code data-line="${k}">${escapeHtml(card[k])}</code>`)
    .join("");
  const files = card.links.length ? `<div>${card.links.map(link).join(" ")}</div>` : "";
  const what = card.kind === "failed" ? "failed drain" : `handed ${escapeHtml(refs(card.tickets))}`;
  return (
    `<div class="card ${card.kind === "failed" ? "failed" : ""}" data-kind="${card.kind}">` +
    `<strong>${escapeHtml(card.repo_name)}</strong> ${what}: ${escapeHtml(card.reason)}${lines}${files}</div>`
  );
}

export function mount(doc, fetchFn, { interval = 5000, setTimer = setInterval } = {}) {
  let state = null, sort = { key: "name", direction: "asc" };
  const render = () => {
    if (!state) return;
    doc.title = tabTitle(state);
    doc.querySelector("#needs-you").innerHTML = state.needs_you.length
      ? "<h2>Needs you</h2>" + state.needs_you.map(renderCard).join("")
      : "";
    doc.querySelector("#repos tbody").innerHTML = sortRows(state.rows, sort.key, sort.direction).map(renderRow).join("");
  };
  const refresh = async () => {
    const response = await fetchFn("/api/state");
    state = await response.json();
    render();
  };
  doc.querySelectorAll("th[data-sort]").forEach((th) =>
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      sort = { key, direction: sort.key === key && sort.direction === "asc" ? "desc" : "asc" };
      render();
    }),
  );
  doc.querySelector("#repos tbody").addEventListener("click", async (event) => {
    const button = event.target.closest?.("button[data-drain]");
    if (!button || button.disabled) return;
    const message = doc.querySelector("#action-message");
    const response = await fetchFn("/api/drain", {
      method: "POST",
      headers: { "X-Board-Token": doc.querySelector('meta[name="board-token"]').content, "Content-Type": "application/json" },
      body: JSON.stringify({ repo: button.dataset.drain }),
    });
    message.textContent = await response.text();
    await refresh().catch(() => {});
  });
  setTimer(() => refresh().catch(() => {}), interval);
  return refresh().then(() => ({ refresh }));
}
