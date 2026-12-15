#!/usr/bin/env python3
"""PROTOTYPE, throwaway (branch prototype/drain-board, 2026-12-15).

Question: what should a live page showing every drain on this machine look like?
Three structurally different variants on one page, switched with ?variant=A|B|C,
the floating bottom bar, or the arrow keys.

Run:  python3 drain/prototype_drain_board.py      then open http://localhost:4790/
Read-only: it reads ~/.cache/agent-jobs/drain-*/, `job-run --status`,
`herdr agent list` and the drain process's children. It changes nothing.
"""
import json
import os
import re
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

JOBS = Path.home() / ".cache/agent-jobs"
PORT = int(os.environ.get("DRAIN_BOARD_PORT", "4790"))
LINE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.*)$")
SUMMARY_HEADS = ("merged:", "closed, no PR:", "handed to Chris:", "deferred:",
                 "spec runs waiting on blockers:", "stopped:", "nothing to drain")


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=8).stdout
    except Exception as e:  # prototype: show, don't handle
        return f"ERR {e}"


def herdr_by_name():
    try:
        agents = json.loads(run(["herdr", "agent", "list"]))["result"]["agents"]
    except Exception:
        return {}
    return {a["name"]: a for a in agents if a.get("name")}


def children(pid):
    """Every descendant's args: what the drain is doing between progress lines."""
    out = run(["ps", "-eo", "pid=,ppid=,etimes=,args="])
    rows = []
    for ln in out.splitlines():
        p = ln.split(None, 3)
        if len(p) == 4:
            rows.append((int(p[0]), int(p[1]), int(p[2]), p[3]))
    kids, frontier = [], {pid}
    while frontier:
        nxt = {r[0] for r in rows if r[1] in frontier}
        kids += [r for r in rows if r[1] in frontier]
        frontier = nxt
    return [{"pid": r[0], "ppid": r[1], "secs": r[2], "args": r[3][:300]} for r in kids]


def parse_progress(text):
    events, bundles, summary, cur_head = [], [], {}, None
    for raw in text.splitlines():
        m = LINE.match(raw)
        if not m:
            continue
        ts, body = m.groups()
        events.append({"ts": ts, "text": body})
        if body.startswith("bundle started: "):
            rest = body[len("bundle started: "):]
            what, _, pane = rest.partition("  pane ")
            bundles.append({"started": ts, "what": what, "pane": pane.strip(),
                            "ended": None, "outcome": None, "events": []})
            cur_head = None
            continue
        if body.startswith("bundle ended: ") and bundles:
            parts = body[len("bundle ended: "):].split("  ", 1)
            bundles[-1]["ended"] = ts
            bundles[-1]["outcome"] = parts[1] if len(parts) > 1 else parts[0]
            continue
        head = next((h for h in SUMMARY_HEADS if body.startswith(h)), None)
        if head:
            cur_head = head.rstrip(":")
            summary.setdefault(cur_head, [])
            tail = body[len(head):].strip()
            if tail:
                summary[cur_head].append(tail)
            continue
        if body.startswith("ended: "):
            summary["ended"] = [body[len("ended: "):]]
            cur_head = None
            continue
        if body.startswith("passed over: "):
            summary.setdefault("passed over", []).append(body[len("passed over: "):])
            continue
        if cur_head and raw[21:].startswith("  "):
            summary[cur_head].append(body.strip())
            continue
        if bundles and bundles[-1]["ended"] is None:
            bundles[-1]["events"].append({"ts": ts, "text": body})
    return events, bundles, summary


PHASES = [  # first match over the drain's live children wins
    (r"e2e\.sh|live-switch-gate", "merge: live gate (./e2e.sh on the merged tree)"),
    (r"deploy\.mjs|deploy #", "deploy"),
    (r"selector_check|changed-tests|npm test|run-tests|pytest", "merge: seam on the PR merged into main"),
    (r"merge-cleanup", "cleanup"),
    (r"claude -p", "choosing the bundle"),
]


STEPS = ["choose", "build", "PR checks", "seam", "live gate", "merge + deploy"]
IDLE_GRACE_MIN, WALL_H = 30, 3  # drain_config.IDLE_GRACE_SECONDS, WALL_CLOCK_SECONDS
_prs = {}


def open_pr(gh, branch):
    hit = _prs.get((gh, branch))
    if hit and time.time() - hit[0] < 45:
        return hit[1]
    raw = run(["gh", "pr", "list", "--repo", gh, "--head", branch, "--state", "all", "--json",
               "number,url,state,mergeStateStatus,isDraft", "--limit", "1"])
    try:
        pr = (json.loads(raw) or [None])[0]
    except Exception:
        pr = None
    _prs[(gh, branch)] = (time.time(), pr)
    return pr


def fmt_secs(s):
    s = int(s)
    return f"{s // 60}m" if s < 3600 else f"{s // 3600}h{(s % 3600) // 60:02d}m"


def derive_story(state, bundles, running, gh):
    """Where the drain is (a step of STEPS), and a sentence saying why and until when."""
    if state != "alive":
        return None
    b = bundles[-1] if bundles and not bundles[-1]["ended"] else None
    drain_py = next((c for c in running if re.search(r"drain\.py", c["args"])), None)
    top = [c for c in running if drain_py and c["ppid"] == drain_py["pid"]]
    joined = "\n".join(c["args"] for c in running)
    last_line = b["events"][-1]["text"] if b and b["events"] else ""

    def cmd_of(c):
        m = re.search(r"sh -c (?:'|\")?(.*)", c["args"])
        return (m.group(1) if m else c["args"]).strip("'\"")[:160]

    if re.search(r"claude -p", joined) and not b:
        c = next(c for c in running if "claude -p" in c["args"])
        return {"step": "choose", "why": f"A one-shot Claude is choosing which ready tickets go in the next bundle "
                f"({fmt_secs(c['secs'])} so far; drain gives it 15m)."}
    if not b:
        return {"step": None, "why": "Between bundles: reading the queue for the next anchor."}
    anchor = re.search(r"#(\d+)", b["what"]).group(1)
    pr = open_pr(gh, f"implement-{anchor}") if gh else None
    pr_txt = f"PR #{pr['number']}" if pr else "no PR yet"
    started = time.mktime(time.strptime(b["started"], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
    in_for = time.time() - started
    wall_end = time.strftime("%H:%M", time.localtime(started + WALL_H * 3600))
    seam = next((c for c in top if "TESTS_JOBS" in c["args"]), None)
    if seam:
        live = next((c for c in running if re.search(r"e2e\.sh", c["args"])), None)
        cmp = "on origin/main to compare" in last_line
        m = re.search(r"per-change command: %s\\n' '([^']+)'", seam["args"])
        what = m.group(1) if m else cmd_of(seam).split("; ", 1)[-1]
        if live:
            return {"step": "live gate", "pr": pr, "why":
                    f"{pr_txt} passed the fast tests; the repo's gate is now driving a full live "
                    f"`./e2e.sh` on the PR merged into main ({fmt_secs(live['secs'])} so far). "
                    f"It merges only if that passes; a refusal (OBS live, a game running) defers it."}
        if cmp:
            return {"step": "seam", "pr": pr, "why":
                    f"The seam failed on {pr_txt} merged into main. Drain is running the same command on "
                    f"plain main ({fmt_secs(seam['secs'])} so far) to see which failures were already "
                    f"red there; red only on the PR hands it to you."}
        return {"step": "seam", "pr": pr, "why":
                f"Worker finished with {pr_txt}. Drain is running the repo's per-change command on the PR "
                f"merged into current main: `{what}` ({fmt_secs(seam['secs'])} so far). "
                f"Pass merges; exit 75 defers; anything else is compared against main."}
    if re.search(r"deploy\.mjs|merge-cleanup|deploy\.py", joined):
        return {"step": "merge + deploy", "pr": pr, "why": f"{pr_txt} merged; running the repo's deploy and cleanup."}
    if re.search(r"pr_settle", joined):
        return {"step": "PR checks", "pr": pr, "why": f"Waiting on {pr_txt}: GitHub's mergeable state "
                f"(up to 1m while UNKNOWN) and running CI checks (up to 30m) before the seam runs."}
    if b.get("herdr") is None:
        return {"step": "build", "pr": pr, "why": f"The worker pane {b['pane']} is gone ({pr_txt}). "
                f"Drain fails the build at its next look unless a PR is open."}
    st = b["herdr"]["status"]
    if st == "working":
        return {"step": "build", "pr": pr, "why": f"Worker is building in pane {b['pane']}, {fmt_secs(in_for)} in "
                f"({pr_txt}). Drain looks every 15s; the 3h wall clock ends at {wall_end}."}
    if st == "blocked":
        return {"step": "build", "stuck": True, "pr": pr, "why": f"Worker is blocked on a permission or question "
                f"dialog nobody answers in a drain. Drain fails it after {IDLE_GRACE_MIN}m blocked. Open pane {b['pane']} to unblock."}
    # idle / done
    if pr and pr.get("state") == "OPEN":
        return {"step": "PR checks", "pr": pr, "why": f"Worker finished with {pr_txt} "
                f"({(pr.get('mergeStateStatus') or '?')}). Drain is settling the PR: waiting for GitHub's "
                f"mergeable state and CI before it runs the seam."}
    return {"step": "build", "stuck": True, "pr": pr, "why": f"Worker went {st} with no PR, {fmt_secs(in_for)} into "
            f"the bundle. Drain allows {IDLE_GRACE_MIN}m idle (a worker is often waiting on its reviewer), "
            f"then nudges it once; idle {IDLE_GRACE_MIN}m more fails the build. Hard stop at {wall_end}."}


def derive_phase(state, bundles, running):
    if state != "alive":
        return None
    joined = "\n".join(r["args"] for r in running)
    for pat, label in PHASES:
        if re.search(pat, joined):
            return label
    b = bundles[-1] if bundles else None
    if not b or b["ended"]:
        return "between bundles"
    h = b.get("herdr") or {}
    if h.get("status") == "working":
        return "worker building"
    if h.get("tokens", {}) and h["tokens"].get("pr"):
        return f"worker done, {h['tokens']['pr']} up; drain settling the PR"
    return f"worker {h.get('status', 'pane gone')}"


REPOS_MD = Path.home() / ".agents/skills/flow/claude/REPOS.md"
_ready = {"at": 0, "data": {}}


def active_repos():
    """The Active list of flow/claude/REPOS.md: (short, path)."""
    text = REPOS_MD.read_text().split("## Archived", 1)[0]
    out = []
    for m in re.finditer(r"^- ([\w.-]+): `([^`]+)`", text, re.M):
        out.append((m.group(1), os.path.expanduser(m.group(2))))
    return out


def ready_counts():
    if time.time() - _ready["at"] < 90:
        return _ready["data"]
    from concurrent.futures import ThreadPoolExecutor

    def one(item):
        short, path = item
        url = run(["git", "-C", path, "remote", "get-url", "origin"]).strip()
        m = re.search(r"github\.com[:/]([^/]+/[^/.]+)", url)
        if not m:
            return short, {"path": path, "gh": None}
        gh = m.group(1)
        res = {"path": path, "gh": gh}
        raw = run(["gh", "issue", "list", "--repo", gh, "--state", "open", "--limit", "500",
                   "--json", "labels"])
        try:
            issues = [[l["name"] for l in i["labels"]] for i in json.loads(raw)]
        except Exception:
            issues = None
        for label in ("ready-for-agent", "ready-for-human", "needs-triage", "needs-info"):
            res[label] = None if issues is None else sum(label in ls for ls in issues)
        triage_roles = {"needs-triage", "needs-info", "ready-for-agent", "ready-for-human",
                        "backlog", "wontfix", "in-progress"}
        res["unlabeled"] = None if issues is None else sum(not (set(ls) & triage_roles) for ls in issues)
        res["triage"] = None if issues is None else res["unlabeled"] + res["needs-triage"] + res["needs-info"]
        return short, res

    with ThreadPoolExecutor(4) as ex:
        _ready["data"] = dict(ex.map(one, active_repos()))
    _ready["at"] = time.time()
    return _ready["data"]


def drains():
    herdr = herdr_by_name()
    out = []
    for d in sorted(JOBS.glob("drain-*")):
        cmd = (d / "cmd").read_text().strip() if (d / "cmd").exists() else ""
        if not cmd.startswith("drain "):
            continue  # job-run names that are not drains (test runs named drain-*)
        repo = cmd.split("--repo", 1)[-1].strip().split()[0] if "--repo" in cmd else "?"
        status_line = run(["job-run", "--status", d.name]).strip().splitlines()
        status_line = status_line[0] if status_line else "unknown"
        state = status_line.split()[0] if status_line else "unknown"
        kv = dict(re.findall(r"(\w+)=(\S+)", status_line))
        text = (d / "progress").read_text(errors="replace") if (d / "progress").exists() else ""
        events, bundles, summary = parse_progress(text)
        for b in bundles:
            a = herdr.get(b["pane"])
            b["herdr"] = ({"status": a.get("agent_status"), "title": a.get("terminal_title_stripped"),
                           "tokens": a.get("tokens")} if a else None)
        running = []
        if state == "alive" and kv.get("pid"):
            running = [c for c in children(int(kv["pid"]))
                       if not re.match(r"^(bash|sh) .*job-run", c["args"])]
        out.append({"phase": derive_phase(state, bundles, running), "name": d.name, "repo": repo, "short": Path(repo).name, "state": state,
                    "status_line": status_line, "kv": kv, "bundles": bundles,
                    "summary": summary, "last_event": events[-1] if events else None,
                    "events": events[-40:], "running": running})
    # alive first, then most recent activity (two stable sorts)
    out.sort(key=lambda x: x["last_event"]["ts"] if x["last_event"] else "", reverse=True)
    out.sort(key=lambda x: x["state"] != "alive")
    repos = ready_counts()
    by_path = {r["path"]: r.get("gh") for r in repos.values()}
    for d in out:
        d["gh"] = by_path.get(d["repo"])
        d["story"] = derive_story(d["state"], d["bundles"], d["running"], d["gh"])
    mem = {k: int(v.split()[0]) // 1024 for k, v in
           (l.split(":", 1) for l in open("/proc/meminfo")) if k == "MemAvailable"}
    return {"now": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "drains": out,
            "repos": repos, "ready_at": _ready["at"], "mem_avail_mb": mem.get("MemAvailable")}


_issues = {}


def issue(gh, n):
    key = (gh, n)
    hit = _issues.get(key)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    raw = run(["gh", "issue", "view", str(n), "--repo", gh, "--json",
               "number,title,state,labels,assignees,createdAt,updatedAt,body,comments,url"])
    try:
        j = json.loads(raw)
    except Exception:
        return {"error": raw[:300]}
    last = j["comments"][-1] if j.get("comments") else None
    blocked = re.findall(r"#(\d+)", (j.get("body") or "").split("## Blocked by", 1)[1]) \
        if "## Blocked by" in (j.get("body") or "") else []
    res = {"number": j["number"], "title": j["title"], "state": j["state"], "url": j["url"],
           "labels": [l["name"] for l in j["labels"]], "created": j["createdAt"],
           "updated": j["updatedAt"], "comments": len(j.get("comments") or []),
           "body": re.sub(r"<!--.*?-->", "", j.get("body") or "", flags=re.S).strip()[:700],
           "blocked_by": blocked[:8],
           "last_comment": {"author": last["author"]["login"], "at": last["createdAt"],
                            "body": re.sub(r"<!--.*?-->", "", last["body"], flags=re.S).strip()[:300]}
           if last else None}
    _issues[key] = (time.time(), res)
    return res


PAGE = r"""<!doctype html><html><head><meta charset=utf-8>
<title>PROTOTYPE drain board</title>
<style>
 :root{color-scheme:dark;--bg:#14161a;--fg:#e6e6e6;--mute:#8a919c;--line:#2a2e35;
  --ok:#4caf7a;--bad:#e05d5d;--warn:#e0a84a;--run:#5aa0e6}
 body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif}
 code,.mono{font-family:ui-monospace,Consolas,monospace;font-size:12.5px}
 .mute{color:var(--mute)} a{color:var(--run)}
 .pill{display:inline-block;padding:1px 7px;border-radius:9px;font-size:12px;font-weight:600}
 .alive{background:#1e3a5a;color:#9fd0ff}.finished{background:#24302a;color:#9bd3b0}
 .killed,.failed{background:#4a2020;color:#ffb0b0}
 .ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}
 #bar{position:fixed;bottom:14px;left:50%;transform:translateX(-50%);background:#f2f2f2;color:#111;
  border-radius:20px;padding:6px 10px;box-shadow:0 4px 18px #0008;font:600 13px system-ui;
  display:flex;gap:10px;align-items:center;z-index:9}
 #bar button{border:0;background:#ddd;border-radius:12px;padding:3px 10px;cursor:pointer;font-weight:700}
 #stamp{position:fixed;top:6px;right:10px;font-size:12px;color:var(--mute)}
 /* A */
 table{border-collapse:collapse;width:100%} th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}
 th{color:var(--mute);font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
 tr.row{cursor:pointer} tr.row:hover{background:#1b1e24} tr.detail td{background:#101215}
 /* B */
 .lane{display:grid;grid-template-columns:230px 1fr;border-bottom:1px solid var(--line);min-height:46px}
 .lane .lab{padding:8px 12px;border-right:1px solid var(--line)}
 .track{position:relative}
 .seg{position:absolute;top:9px;height:26px;border-radius:4px;font-size:11.5px;padding:4px 6px;
  box-sizing:border-box;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;cursor:default}
 .seg.m{background:#2c5a3e}.seg.h{background:#6a4a1c}.seg.x{background:#5a2626}.seg.r{background:#1f4c7a;
  background-image:repeating-linear-gradient(45deg,#ffffff10 0 8px,transparent 8px 16px)}
 .tick{position:absolute;top:0;bottom:0;border-left:1px dashed #ffffff14;font-size:10.5px;color:var(--mute);padding-left:3px}
 /* C */
 .wrap{max-width:1100px;margin:0 auto;padding:18px 18px 80px}
 .card{border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:10px 0;background:#181b20}
 .card.need{border-left:4px solid var(--warn)} .card.red{border-left:4px solid var(--bad)}
 .chips span{display:inline-block;margin:3px 6px 0 0;padding:2px 8px;border:1px solid var(--line);border-radius:10px;font-size:12px}
 .ctl{background:#2a3340;color:#e6e6e6;border:1px solid #3a4655;border-radius:6px;padding:4px 10px;cursor:pointer;font-weight:600}
 .ctl.big{padding:7px 16px;font-size:14px;background:#1f5d99;border-color:#2b74bd}
 .ctl:hover{background:#344255}.ctl[disabled]{opacity:.35;cursor:not-allowed}
 #pop button{background:#2a3340;color:#e6e6e6;border:1px solid #3a4655;border-radius:6px;padding:4px 12px;margin-right:6px;cursor:pointer}
 .steps{display:flex;gap:2px;margin-bottom:5px}
 .st{font-size:10.5px;padding:1px 6px;background:#20242b;color:#5d646e;border-radius:3px}
 .st.done{color:#9bd3b0;background:#1f2d25}.st.now{color:#fff;background:#1f5d99;font-weight:700}.st.stuck{color:#1a1a1a;background:var(--warn);font-weight:700}
 .why{font-size:13px;line-height:1.4} .why code{background:#0d0f12;padding:0 4px;border-radius:3px;font-size:12px}
 th.sortable{cursor:pointer;user-select:none} th.sortable:hover{color:var(--fg)}
 .tk{border-bottom:1px dotted #8a919c;cursor:help}
 #tip{display:none;position:fixed;z-index:20;width:460px;max-height:420px;overflow:hidden;background:#1d2128;border:1px solid #3a404a;
  border-radius:10px;padding:12px 14px;box-shadow:0 10px 40px #000c;font-size:13px;pointer-events:none}
 #tip .lbl{display:inline-block;margin:2px 4px 0 0;padding:0 6px;border-radius:8px;background:#2a3340;font-size:11.5px}
 #tip .body{white-space:pre-wrap;color:#c8ccd2;margin-top:8px;max-height:170px;overflow:hidden;font-size:12.5px}
 h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute);margin:22px 0 4px}
</style></head><body>
<div id=stamp></div><div id=tip></div><div id=pop style="display:none;position:fixed;top:80px;left:50%;transform:translateX(-50%);width:820px;max-height:80vh;overflow:auto;background:#1d2128;border:1px solid #3a404a;border-radius:10px;padding:14px 16px;z-index:10;box-shadow:0 10px 40px #000a"></div><div id=root></div>
<div id=bar><button id=prev>&larr;</button><span id=lab></span><button id=next>&rarr;</button></div>
<script>
const V=[["D","C's inbox on A's table, every repo, controls"],["A","Table: one row per drain"],["B","Timeline: swimlanes over the day"],["C","Inbox: what needs you first"]];
let cur=new URLSearchParams(location.search).get("variant")||"D", data=null, open=new Set();
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const t=s=>s?new Date(s):null;
const ago=s=>{if(!s)return"";const d=(Date.now()-t(s))/1000;return d<60?Math.round(d)+"s":d<3600?Math.round(d/60)+"m":d<86400?(d/3600).toFixed(1)+"h":Math.round(d/86400)+"d"};
const hm=s=>s?t(s).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"}):"";
const linkify=s=>esc(s).replace(/https:\/\/github\.com\/[\w.\/-]+\/(pull|issues)\/(\d+)/g,(u,k,n)=>`<a href="${u}" target=_blank>${k=="pull"?"PR":"#"}${n}</a>`);
const inflight=d=>{const b=d.bundles.at(-1);return b&&!b.ended&&d.state=="alive"?b:null};
const outcomeCls=o=>!o?"":o.startsWith("merged")?"ok":o.startsWith("handed")?"warn":"bad";
const stateCls=d=>d.state=="alive"?"alive":(d.kv.rc&&d.kv.rc!="0")||d.state=="killed"?"failed":"finished";
const phase=d=>{const b=inflight(d);const e=b&&b.events.at(-1);return (d.phase||"")+(e?" · last line: "+e.text:"")};
const nowRunning=d=>d.running.length?d.running.at(-1).args:"";
function setV(v){cur=v;const u=new URL(location);u.searchParams.set("variant",v);history.replaceState(null,"",u);render()}
function step(k){const i=V.findIndex(x=>x[0]==cur);setV(V[(i+k+V.length)%V.length][0])}
prev.onclick=()=>step(-1);next.onclick=()=>step(1);
addEventListener("keydown",e=>{if(e.target.closest("input,textarea,[contenteditable]"))return;if(e.key=="ArrowLeft")step(-1);if(e.key=="ArrowRight")step(1)});

function herdrBadge(b){if(!b||!b.herdr)return'<span class=mute>pane gone</span>';const s=b.herdr.status;
 return `<span class="pill ${s=="working"?"alive":s=="idle"?"finished":"failed"}">${esc(s)}</span>`}

function A(){ // dense table, click a row for its history
 let h=`<div class=wrap style="max-width:none"><table><tr><th>Drain</th><th>State</th><th>In flight</th><th>Phase / running now</th><th>Last line</th><th>Done this drain</th></tr>`;
 for(const d of data.drains){const b=inflight(d);const ended=d.bundles.filter(x=>x.ended);
  h+=`<tr class=row data-n="${d.name}"><td><b>${esc(d.short)}</b></td>
  <td><span class="pill ${stateCls(d)}">${esc(d.state)}${d.kv.rc&&d.kv.rc!="0"?" rc="+d.kv.rc:""}</span></td>
  <td>${b?`${esc(b.what)}<br><span class=mute>${esc(b.pane)}</span> ${herdrBadge(b)}`:'<span class=mute>-</span>'}</td>
  <td class=mono>${b?esc(phase(d)):""}${nowRunning(d)?`<div class=mute>&#9654; ${esc(nowRunning(d).slice(0,140))}</div>`:""}</td>
  <td class=mute>${d.last_event?ago(d.last_event.ts)+" ago":""}</td>
  <td>${ended.map(x=>`<span class="${outcomeCls(x.outcome)}" title="${esc(x.outcome)}">${esc(x.what.split(" ")[0])}</span>`).join(" ")}</td></tr>`;
  if(open.has(d.name))h+=`<tr class=detail><td colspan=6><div class=mono>${esc(d.status_line)}</div>
   ${ended.map(x=>`<div>${esc(x.what)} &rarr; <span class=${outcomeCls(x.outcome)}>${linkify(x.outcome)}</span></div>`).join("")}
   ${Object.entries(d.summary).map(([k,v])=>`<div><b>${esc(k)}</b> ${v.map(linkify).join("<br>")}</div>`).join("")}
   <details><summary class=mute>last ${d.events.length} progress lines</summary><pre class=mono>${d.events.map(e=>hm(e.ts)+"  "+esc(e.text)).join("\n")}</pre></details></td></tr>`}
 return h+"</table></div>"}

function B(){ // swimlanes on a 12h clock
 const end=Date.now(),span=12*3600e3,start=end-span,x=s=>Math.max(0,(t(s)-start)/span*100);
 let ticks="";for(let k=0;k<=12;k+=2){const at=new Date(start+k*3600e3);ticks+=`<div class=tick style="left:${k/12*100}%">${at.getHours()}:00</div>`}
 let h=`<div style="padding:10px 0 80px">`;
 for(const d of data.drains){let segs="";
  for(const b of d.bundles){const e=b.ended||(d.state=="alive"?data.now:b.started);if(t(e)<start)continue;
   const l=x(b.started),w=Math.max(.6,x(e)-l),cls=!b.ended?"r":outcomeCls(b.outcome)=="ok"?"m":outcomeCls(b.outcome)=="warn"?"h":"x";
   segs+=`<div class="seg ${cls}" style="left:${l}%;width:${w}%" title="${esc(b.what)}\n${esc(b.outcome||phase(d))}">${esc(b.what)}</div>`}
  const live=d.state=="alive";
  h+=`<div class=lane><div class=lab><b>${esc(d.short)}</b> <span class="pill ${stateCls(d)}">${esc(d.state)}</span>
   <div class="mute mono" style="font-size:11px">${live?esc((nowRunning(d)||phase(d)).slice(0,60)):"last "+ago(d.last_event?.ts)+" ago"}</div></div>
   <div class=track>${ticks}${segs}</div></div>`}
 return h+`<div class=mute style="padding:8px 12px">green merged &middot; amber handed to you &middot; red other &middot; striped blue in flight &middot; last 12 h</div></div>`}

function C(){ // what needs Chris, then what's moving, then quiet drains
 const need=[],red=[];
 for(const d of data.drains.filter(d=>typeof recent!="function"||recent(d))){for(const b of d.bundles)if(b.ended&&b.outcome.startsWith("handed"))need.push([d,b]);
  if(d.kv.rc&&d.kv.rc!="0"||d.state=="killed")red.push(d);
  for(const l of d.summary["handed to Chris"]||[])need.push([d,{what:l,outcome:"handed to Chris (summary)",ended:d.last_event?.ts}])}
 const deploys=data.drains.flatMap(d=>d.events.filter(e=>/^deploy|^  deploy:|Still owed/.test(e.text)).map(e=>[d,e]));
 let h=`<div class=wrap><h2>Needs you (${need.length+red.length})</h2>`;
 if(!need.length&&!red.length)h+=`<div class=mute>Nothing handed to you.</div>`;
 for(const d of red)h+=`<div class="card red"><b>${esc(d.short)}</b> drain ${esc(d.state)} <span class=mono>${esc(d.status_line)}</span><div class=mono>${esc(d.last_event?.text)}</div></div>`;
 for(const [d,b] of need)h+=`<div class="card need"><b>${esc(d.short)}</b> &middot; ${tk(b.what,d.gh)} <span class=mute>${ago(b.ended)} ago</span><div>${linkify(b.outcome)}</div></div>`;
 h+=`<h2>Moving now</h2>`;
 for(const d of data.drains.filter(d=>d.state=="alive")){const b=inflight(d);
  h+=`<div class=card><b>${esc(d.short)}</b> <span class="pill alive">alive</span> <span class=mute>since ${hm(d.kv.started)}</span>
  ${b?`<div style="font-size:16px;margin-top:4px">${esc(b.what)}</div><div class=mute>pane ${esc(b.pane)} ${herdrBadge(b)} &middot; ${ago(b.started)} in</div>
   <div class=mono style="margin-top:6px">${esc(phase(d))}</div>${d.running.map(r=>`<div class="mono mute">&#9654; ${esc(r.args.slice(0,160))} <i>${r.secs}s</i></div>`).join("")}`
   :`<div class=mute>between bundles: ${esc(d.last_event?.text)}</div>`}
  <div class=chips>${d.bundles.filter(x=>x.ended).map(x=>`<span class=${outcomeCls(x.outcome)}>${esc(x.what.split(" ")[0])} ${esc(x.outcome.split(" ")[0])}</span>`).join("")}</div></div>`}
 h+=`<h2>Quiet</h2><div class=chips>${data.drains.filter(d=>d.state!="alive").map(d=>`<span title="${esc(d.status_line)}">${esc(d.short)} &middot; ${esc((d.summary.ended||["?"])[0])} &middot; ${ago(d.last_event?.ts)}</span>`).join("")}</div>`;
 if(deploys.length)h+=`<h2>Deploy lines</h2>`+deploys.slice(-8).map(([d,e])=>`<div class=mono><b>${esc(d.short)}</b> ${hm(e.ts)} ${linkify(e.text)}</div>`).join("");
 return h+"</div>"}

function cmdFor(kind,short,path){return kind=="drain"
 ?`job-run --name drain-${path.split("/").pop()} --timeout 0 --memory 8G -- drain --repo ${path}`
 :`herdr workspace create --cwd ${path} --label triage-${short} --focus\n# then herdr agent start (claude) in its pane and herdr agent prompt "/triage"  (sketch: exact start flags unchecked)`}
function stub(kind,short,path){ // PROTOTYPE: shows the command, runs nothing
 pop.innerHTML=`<b>${kind=="drain"?"Start drain":"Start triage"}: ${esc(short)}</b>
  <div class=mute style="margin:6px 0">Prototype: this button runs nothing. The real one would run:</div>
  <pre class=mono style="white-space:pre-wrap;background:#0d0f12;padding:8px;border-radius:6px">${esc(cmdFor(kind,short,path))}</pre>
  <button onclick="navigator.clipboard.writeText(${esc(JSON.stringify(cmdFor(kind,short,path)))});this.textContent='copied'">Copy</button>
  <button onclick="pop.style.display='none'">Close</button>`;pop.style.display="block"}
const RECENT_DAYS=3;
const recent=d=>d&&(d.state=="alive"||(d.last_event&&(Date.now()-t(d.last_event.ts))/864e5<RECENT_DAYS));
const STEPS=["choose","build","PR checks","seam","live gate","merge + deploy"];
function strip(st){if(!st||!st.step)return"";const i=STEPS.indexOf(st.step);
 return `<div class=steps>${STEPS.map((s,k)=>`<span class="st ${k<i?"done":k==i?(st.stuck?"stuck":"now"):""}">${s}</span>`).join("")}</div>`}
const tk=(str,gh)=>gh?esc(str).replace(/#(\d+)/g,`<span class=tk data-gh="${esc(gh)}" data-n="$1">#$1</span>`):esc(str);
let sortK=null,sortDir=1;
const SORTS={repo:(a,b)=>a.sh.localeCompare(b.sh),ready:(a,b)=>(a.ra??-1)-(b.ra??-1),
 drain:(a,b)=>(a.rank-b.rank)||((a.last||"")<(b.last||"")?-1:1),inflight:(a,b)=>(a.b?a.b.started:"").localeCompare(b.b?b.b.started:""),
 phase:(a,b)=>(STEPS.indexOf(a.d?.story?.step)-STEPS.indexOf(b.d?.story?.step)),done:(a,b)=>a.ended.length-b.ended.length,triage:(a,b)=>(a.r.triage??-1)-(b.r.triage??-1)};
function sortBy(k){if(sortK==k){if(sortDir==-1){sortK=null;sortDir=1}else sortDir=-1}else{sortK=k;sortDir=1}render()}
const th=(k,label)=>`<th class=sortable onclick="sortBy('${k}')">${label}${sortK==k?(sortDir==1?" &#9650;":" &#9660;"):""}</th>`;
const liveShorts=()=>{const p2s={};for(const [k,r] of Object.entries(data.repos))p2s[r.path]=k;
 return new Set(data.drains.filter(d=>d.state=="alive").map(d=>p2s[d.repo]||d.short))};
const drainable=()=>{const live=liveShorts();return Object.entries(data.repos).filter(([k,r])=>r["ready-for-agent"]>0&&!live.has(k))};
const triagable=()=>Object.entries(data.repos).filter(([k,r])=>r.triage>0);
function allStub(kind){const DRAIN_MB=8192;
 const live=data.drains.filter(d=>d.state=="alive").length;
 const list=(kind=="drain"?drainable():triagable()).sort((a,b)=>(b[1][kind=="drain"?"ready-for-agent":"triage"])-(a[1][kind=="drain"?"ready-for-agent":"triage"]));
 const fit=Math.max(0,Math.floor((data.mem_avail_mb-live*DRAIN_MB)/DRAIN_MB));
 const rows=list.map(([k,r],i)=>{const n=r[kind=="drain"?"ready-for-agent":"triage"];
  const when=kind=="drain"?(i<fit?'<span class=ok>starts now</span>':'<span class=warn>queued: starts when a drain ends</span>'):'<span class=warn>opens a pane that will grill you</span>';
  return `<tr><td><b>${esc(k)}</b></td><td>${n}</td><td>${when}</td><td class=mono style="font-size:11px">${esc(cmdFor(kind,k,r.path).split("\n")[0])}</td></tr>`}).join("");
 pop.innerHTML=`<b>${kind=="drain"?"Drain all":"Triage all"}: ${list.length} repos</b>
  <div class=mute style="margin:6px 0">Prototype: runs nothing. ${kind=="drain"
   ?`Each drain claims 8G under job-run, which refuses one that does not fit. About ${Math.round(data.mem_avail_mb/1024)}G is free with ${live} drains live, so about ${fit} more fit now; the rest queue, most ready tickets first. Repos with a live drain are skipped.`
   :`Triage is interactive: each pane walks its queue and grills you on your own needs-info tickets. Counts are unlabeled + needs-triage + needs-info.`}</div>
  <table>${rows}</table><button onclick="pop.style.display='none'">Close</button>`;pop.style.display="block"}
function D(){
 const p2s={};for(const [k,r] of Object.entries(data.repos))p2s[r.path]=k;
 const byRepo={};for(const d of data.drains)byRepo[p2s[d.repo]||d.short]=d;
 const shorts=[...new Set([...Object.keys(data.repos),...Object.keys(byRepo)])];
 const live=s=>byRepo[s]?.state=="alive";
 shorts.sort((a,b)=>(live(b)-live(a))||((data.repos[b]?.["ready-for-agent"]||0)-(data.repos[a]?.["ready-for-agent"]||0))||a.localeCompare(b));
 const inbox=C().split("<h2>Moving now</h2>")[0].replace("<div class=wrap>","");
 const totalReady=Object.values(data.repos).reduce((n,r)=>n+(r["ready-for-agent"]||0),0);
 let h=`<div class=wrap style="max-width:none">${inbox}
  <div style="margin:18px 0 4px;display:flex;gap:8px;align-items:center">
   <button class="ctl big" onclick="allStub('drain')">Drain all (${drainable().length})</button>
   <button class="ctl big" onclick="allStub('triage')">Triage all (${triagable().length})</button></div>
  <h2>Repos &middot; ${totalReady} ready-for-agent &middot; ${data.drains.filter(d=>d.state=="alive").length} drains live <span style="text-transform:none;letter-spacing:0">(counts ${ago(new Date(data.ready_at*1000).toISOString())} old)</span></h2>
  <table><tr>${th("repo","Repo")}${th("ready","Ready")}${th("triage","Triage")}${th("drain","Drain")}${th("inflight","In flight")}${th("phase","Where it is, and why")}${th("done","Done this drain")}<th></th></tr>`;
 const rows=shorts.map(sh=>{const r=data.repos[sh]||{},d=byRepo[sh];return{sh,r,d,b:d&&inflight(d),ra:r["ready-for-agent"],
  rank:!d?3:d.state=="alive"?0:stateCls(d)=="failed"?1:2,last:d?.last_event?.ts,phase:d?.phase,ended:d&&recent(d)?d.bundles.filter(x=>x.ended):[]}});
 if(sortK)rows.sort((a,b)=>SORTS[sortK](a,b)*sortDir);
 for(const {sh,r,d,b,ended} of rows){const ra=r["ready-for-agent"],rh=r["ready-for-human"];const gh=r.gh;
  const path=r.path||d?.repo;
  h+=`<tr class=row data-n="${d?d.name:""}"><td><b>${esc(sh)}</b>${r.gh?`<div class=mute style="font-size:12px"><a href="https://github.com/${r.gh}/issues?q=is%3Aopen+label%3Aready-for-agent" target=_blank>${esc(r.gh)}</a></div>`:""}</td>
  <td><span style="font-size:18px;font-weight:700" class="${ra?"":"mute"}">${ra??"?"}</span>${rh?`<div class=warn style="font-size:12px">${rh} for you</div>`:""}</td>
  <td><span style="font-size:15px;font-weight:600" class="${r.triage?"":"mute"}" title="unlabeled ${r.unlabeled??"?"} · needs-triage ${r["needs-triage"]??"?"} · needs-info ${r["needs-info"]??"?"}">${r.triage??"?"}</span></td>
  <td>${d&&recent(d)?`<span class="pill ${stateCls(d)}">${esc(d.state)}${d.kv.rc&&d.kv.rc!="0"?" rc="+d.kv.rc:""}</span><div class=mute style="font-size:12px">${d.last_event?ago(d.last_event.ts)+" ago":""}</div>`:d?`<span class=mute style="font-size:12px">last ran ${ago(d.last_event?.ts)} ago</span>`:'<span class=mute>never</span>'}</td>
  <td>${b?`${tk(b.what,gh)}<br><span class=mute>${esc(b.pane)}</span> ${herdrBadge(b)}`:'<span class=mute>-</span>'}</td>
  <td style="max-width:520px">${d&&d.story?`${strip(d.story)}<div class="why ${d.story.stuck?"warn":""}">${esc(d.story.why).replace(/`([^`]+)`/g,"<code>$1</code>")}</div>`:""}</td>
  <td>${recent(d)?ended.map(x=>`<span class="${outcomeCls(x.outcome)}">${tk(x.what.split(" ")[0],gh)}</span>`).join(" "):""}</td>
  <td style="white-space:nowrap">${path?`<button class=ctl ${live(sh)?"disabled title='a drain is already running here'":""} onclick="event.stopPropagation();stub('drain','${esc(sh)}','${esc(path)}')">Drain</button>
   <button class=ctl onclick="event.stopPropagation();stub('triage','${esc(sh)}','${esc(path)}')">Triage</button>`:""}</td></tr>`;
  if(d&&open.has(d.name))h+=`<tr class=detail><td colspan=8><div class=mono>${esc(d.status_line)}</div>
   ${ended.map(x=>`<div>${esc(x.what)} &rarr; <span class=${outcomeCls(x.outcome)}>${linkify(x.outcome)}</span></div>`).join("")}
   <pre class=mono>${d.events.map(e=>hm(e.ts)+"  "+esc(e.text)).join("\n")}</pre></td></tr>`}
 return h+"</table></div>"}

function render(){if(!data)return;const v=V.find(x=>x[0]==cur)||V[0];lab.textContent=`${v[0]} (${v[1]})`;
 root.innerHTML={A,B,C,D}[v[0]]();stamp.textContent="PROTOTYPE · refreshed "+new Date().toLocaleTimeString();
 document.querySelectorAll("tr.row").forEach(r=>r.onclick=()=>{const n=r.dataset.n;open.has(n)?open.delete(n):open.add(n);render()})}
const tipCache={};let tipKey=null;
function placeTip(e){const w=480,h=tip.offsetHeight||300;let x=e.clientX+14,y=e.clientY+16;
 if(x+w>innerWidth)x=e.clientX-w-10;if(y+h>innerHeight)y=Math.max(8,innerHeight-h-8);tip.style.left=x+"px";tip.style.top=y+"px"}
function tipHtml(j){if(j.error)return`<span class=bad>${esc(j.error)}</span>`;
 return`<div><b>#${j.number} ${esc(j.title)}</b></div>
 <div class=mute style="margin-top:3px">${esc(j.state.toLowerCase())} · opened ${ago(j.created)} ago · updated ${ago(j.updated)} ago · ${j.comments} comments</div>
 <div style="margin-top:4px">${j.labels.map(l=>`<span class=lbl>${esc(l)}</span>`).join("")}</div>
 ${j.blocked_by.length?`<div class=warn style="margin-top:4px">blocked by ${j.blocked_by.map(n=>"#"+n).join(" ")}</div>`:""}
 <div class=body>${esc(j.body)}</div>
 ${j.last_comment?`<div class=mute style="margin-top:8px;border-top:1px solid #333;padding-top:6px"><b>${esc(j.last_comment.author)}</b> ${ago(j.last_comment.at)} ago: ${esc(j.last_comment.body)}</div>`:""}`}
document.addEventListener("mouseout",e=>{const el=e.target.closest(".tk");if(el&&!(e.relatedTarget&&el.contains(e.relatedTarget))){tip.style.display="none";tipKey=null}});
document.addEventListener("mouseover",async e=>{const el=e.target.closest(".tk");if(!el)return;
 const key=el.dataset.gh+"#"+el.dataset.n;if(key==tipKey)return;tipKey=key;tip.style.display="block";placeTip(e);
 if(!tipCache[key]){tip.innerHTML=`<span class=mute>loading #${esc(el.dataset.n)}…</span>`;
  tipCache[key]=await (await fetch(`/api/issue?gh=${encodeURIComponent(el.dataset.gh)}&n=${el.dataset.n}`)).json()}
 if(tipKey==key)tip.innerHTML=tipHtml(tipCache[key])});
document.addEventListener("mousemove",e=>{if(tip.style.display=="block")placeTip(e)});
async function poll(){try{data=await (await fetch("/api/drains")).json();render()}catch(e){stamp.textContent="fetch failed "+e}}
poll();setInterval(poll,4000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            self.serve()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser closed the page mid-response
        except Exception as e:
            print(f"request {self.path} failed: {type(e).__name__}: {e}", flush=True)
            try:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
            except Exception:
                pass

    def serve(self):
        if self.path.startswith("/api/issue?"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            body, ctype = json.dumps(issue(q["gh"][0], int(q["n"][0]))).encode(), "application/json"
        elif self.path.startswith("/api/drains"):
            body, ctype = json.dumps(drains()).encode(), "application/json"
        else:
            body, ctype = PAGE.encode(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"PROTOTYPE drain board: http://localhost:{PORT}/?variant=A")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
