#!/usr/bin/env python3
"""Render recent commits across every workspace repo into one local HTML page.

Usage: generate.py [RANGE]
  RANGE: a count (20), a duration (3d, 2w), or a git rev range (abc..main).
  Default: 7d. Output: ~/.claude/landed.html — one tab per repo with commits.
"""

import datetime
import html
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "all-audits" / "harness"))
import pagelib

sys.path.insert(0, str(REPO / "common"))
from shellcmd import CmdError, default_branch, origin_slug
from shellcmd import git as _git

# Dracula Theme Soft — the user's VS Code theme. Landed is dark-only by
# choice (see `.audit-ignore.md`), so it keeps its own palette on top of the
# shell's base.css instead of the `--vt-*` tokens.
PALETTE = """main { --vt-measure: 1400px; }
.vt-theme-toggle { display:none; } /* palette is fixed dark; the shell's toggle would be inert */
:root { --bg:#191A21; --card:#282A36; --ink:#F6F6F4; --mut:#7B7F8B; --line:#44475A;
  --accent:#BF9EEE; --add:#62E884; --rem:#EE6666; --chip:#343746; --dhbg:#21222C; }
body { background:var(--bg); color:var(--ink); font:15px/1.55 'Fira Code',Consolas,'Courier New',monospace;
  max-width:1400px; margin:0 auto; padding:2.5rem 1.25rem 5rem; }
h1 { font:600 1.7rem/1.2 'Fira Code',Consolas,'Courier New',monospace; margin:0; }
.range { color:var(--mut); margin:.4rem 0 1.2rem; }
.tabs { display:flex; gap:.4rem; flex-wrap:wrap; border-bottom:1px solid var(--line); padding-bottom:.6rem; }
.tab { font:500 .82rem/1 'Fira Code',Consolas,'Courier New',monospace; color:var(--mut); background:var(--chip);
  border:1px solid var(--line); border-radius:99px; padding:.45rem .8rem; cursor:pointer; }
.tab.on { color:var(--bg); background:var(--accent); border-color:var(--accent); }
.tab.on .tn { color:var(--bg); }
.tab.zero { opacity:.4; }
.age { font:500 .75rem/1 'Fira Code',Consolas,'Courier New',monospace; color:var(--mut); background:var(--chip);
  border:1px solid var(--line); border-radius:4px; padding:.25rem .5rem; cursor:pointer; margin-left:.25rem; }
.age.on { color:var(--bg); background:var(--accent); border-color:var(--accent); }
.tn { color:var(--accent); }
.sub { color:var(--mut); margin:1rem 0 0; } .sub b { color:var(--accent); font-weight:600; }
h2 { font:500 .85rem/1 'Fira Code',Consolas,'Courier New',monospace; text-transform:uppercase; letter-spacing:.08em;
  color:var(--mut); border-bottom:1px solid var(--line); padding-bottom:.5rem; margin:2.4rem 0 1rem; }
.commit { background:var(--card); border:1px solid var(--line); border-radius:6px; margin:0 0 .6rem; }
.commit summary { cursor:pointer; padding:.7rem .9rem; list-style:none;
  display:grid; grid-template-columns:minmax(0,45%) minmax(0,1fr); gap:.3rem 1rem; align-items:start; }
.commit summary::-webkit-details-marker { display:none; }
.subj { overflow-wrap:break-word; }
.preview { color:var(--mut); font-size:.85rem; line-height:1.45; white-space:pre-line;
  border-left:1px solid var(--line); padding-left:1rem; align-self:stretch;
  display:-webkit-box; -webkit-line-clamp:4; -webkit-box-orient:vertical; overflow:hidden; }
.nobody { font-style:italic; opacity:.6; }
@media (max-width:900px) { .commit summary { grid-template-columns:1fr; }
  .preview { border-left:none; padding-left:0; } }
.commit[open] summary { border-bottom:1px solid var(--line); }
.subj { font-weight:500; display:block; }
.meta { display:flex; align-items:center; gap:.6rem; margin-top:.35rem; flex-wrap:wrap;
  font:400 .78rem/1 'Fira Code',Consolas,'Courier New',monospace; color:var(--mut); }
.hash { color:var(--accent); text-decoration:none; background:var(--chip); padding:.2rem .4rem; border-radius:4px; }
.hash:hover, .issue:hover { text-decoration:underline; }
.badge { color:var(--accent); border:1px solid var(--accent); border-radius:99px; padding:.15rem .5rem; }
.mark { color:var(--bg); background:var(--accent); border-radius:99px; padding:.15rem .5rem; }
.commit.marked { border-color:var(--accent); }
.issue { color:var(--mut); text-decoration:none; }
.bar { display:inline-flex; height:8px; border-radius:2px; overflow:hidden; }
.ba { background:var(--add); } .br { background:var(--rem); }
.counts { font-variant-numeric:tabular-nums; }
.cbody { color:var(--mut); margin:.8rem .9rem 0; max-width:65ch; }
.files { margin:.8rem .9rem; border-collapse:collapse; font:400 .78rem/1.6 'Fira Code',Consolas,'Courier New',monospace; }
.files td { padding:0 .9rem 0 0; } .fa { color:var(--add); } .fr { color:var(--rem); }
.fp { color:var(--ink); }
.dwrap summary { cursor:pointer; list-style:none; color:var(--accent); font-size:.78rem;
  padding:.5rem .9rem; border-top:1px solid var(--line); }
.dwrap summary::-webkit-details-marker { display:none; }
.dwrap summary::before { content:"▸ "; } .dwrap[open] summary::before { content:"▾ "; }
.diff { margin:0; padding:.8rem .9rem; overflow-x:auto; background:var(--dhbg);
  font:400 .75rem/1.5 'Fira Code',Consolas,'Courier New',monospace; border-radius:0 0 6px 6px; }
.da { color:var(--add); } .dr { color:var(--rem); } .dh { color:var(--accent); }
.dg,.df { color:var(--mut); font-weight:600; }
.skip { color:var(--mut); margin:.8rem .9rem; } .skip a { color:var(--accent); }
a { color:var(--accent); }
[hidden] { display:none !important; }"""

SCRIPT = """\
<script>
const tabs = document.querySelectorAll(".tab");
function show(name) {
  tabs.forEach(t => t.classList.toggle("on", t.dataset.pane === name));
  document.querySelectorAll(".pane").forEach(p => p.hidden = p.id !== "pane-" + name);
  try { localStorage.setItem("landed-tab", name); } catch (e) {}
}
tabs.forEach(t => t.addEventListener("click", () => show(t.dataset.pane)));
let last = null;
try { last = localStorage.getItem("landed-tab"); } catch (e) {}
show([...tabs].some(t => t.dataset.pane === last) ? last : tabs[0].dataset.pane);

const ages = document.querySelectorAll(".age");
function applyAge(days) {
  const cutoff = days > 0 ? Date.now() - days * 864e5 : 0;
  ages.forEach(b => b.classList.toggle("on", +b.dataset.days === days));
  document.querySelectorAll(".commit").forEach(c => {
    c.hidden = cutoff > 0 && new Date(c.dataset.dt.replace(" ", "T")) < cutoff;
  });
  document.querySelectorAll("h2.day").forEach(h => {
    h.hidden = !h.parentElement.querySelector(
      `.commit[data-day="${h.dataset.day}"]:not([hidden])`);
  });
  tabs.forEach(t => {
    const pane = document.getElementById("pane-" + t.dataset.pane);
    const n = pane.querySelectorAll(".commit:not([hidden])").length;
    t.querySelector(".tn").textContent = n;
    t.classList.toggle("zero", n === 0);
  });
  try { localStorage.setItem("landed-age", days); } catch (e) {}
}
ages.forEach(b => b.addEventListener("click", () => applyAge(+b.dataset.days)));
let age = 0;
try { age = +localStorage.getItem("landed-age") || 0; } catch (e) {}
applyAge(age);
</script>"""

HOME = Path.home()
OUT = HOME / ".claude" / "landed.html"
CAP = 50
READ_ONE_IN = 10


def default_roots(home):
    """Every repo under `home`/src plus the skills repo. A linked worktree's `.git` is a file:
    it repeats its main repo's commits, so it is no repo of its own."""
    roots = sorted(p for p in home.glob("src/*") if (p / ".git").is_dir())
    return [*roots, home / ".agents" / "skills"]


ROOTS = default_roots(HOME)


@dataclass
class Commit:
    full_hash: str
    short_hash: str
    date: str
    subject: str
    body: str
    closes: list
    agent: bool
    files: list = field(default_factory=list)
    add: int = 0
    rem: int = 0
    diff: str = None


def git(repo, *a):
    return _git(["-C", str(repo), *a]).stdout


def log_args(range_arg):
    if re.fullmatch(r"\d+", range_arg):
        return [f"-{range_arg}"]
    m = re.fullmatch(r"(\d+)([dw])", range_arg)
    if m:
        n, unit = int(m.group(1)), {"d": "days", "w": "weeks"}[m.group(2)]
        return [f"-{CAP}", f"--since={n} {unit} ago"]
    return [range_arg]  # rev range, verbatim


def github_base(repo):
    """The repo's GitHub URL for commit links, or None: a repo with no origin (or one git cannot
    read) is listed without links, since its commits were already read by `collect`."""
    try:
        slug = origin_slug(str(repo))
    except CmdError:
        return None
    return f"https://github.com/{slug}" if slug else None


def collect(repo, range_arg):
    branch = default_branch(str(repo))
    raw = git(
        repo,
        "log",
        *log_args(range_arg),
        "--date=format:%Y-%m-%d %H:%M",
        "--pretty=format:%x1e%H%x1f%h%x1f%ad%x1f%s%x1f%b",
        branch,
    )
    commits = []
    for rec in raw.split("\x1e"):
        if not rec.strip():
            continue
        H, h, ad, s, b = (rec.split("\x1f") + [""] * 5)[:5]
        files, add, rem = [], 0, 0
        for line in git(repo, "show", "--numstat", "--format=", H).splitlines():
            m = line.split("\t")
            if len(m) == 3:
                a = 0 if m[0] == "-" else int(m[0])
                r = 0 if m[1] == "-" else int(m[1])
                add += a
                rem += r
                files.append((m[2], a, r))
        commits.append(
            Commit(
                full_hash=H,
                short_hash=h,
                date=ad,
                subject=s,
                body=re.sub(r"(Closes #\d+|Co-Authored-By:.*)", "", b).strip(),
                closes=sorted(set(re.findall(r"Closes #(\d+)", b))),
                agent="Co-Authored-By: Claude" in b,
                files=files,
                add=add,
                rem=rem,
                diff=git(repo, "show", "--format=", H) if add + rem <= 400 else None,
            )
        )
    return commits


esc = html.escape


def read_this_one(full_hash):
    """A random sample of commits to read, whatever their size. Drawn from the hash, so
    a rebuild of the page marks the same commits. One-way commits stay in the sample: a commit
    carries no door line."""
    return int(full_hash, 16) % READ_ONE_IN == 0


def link(gh, path, text, cls=""):
    if not gh:
        return f'<span class="{cls}">{text}</span>' if cls else ""
    attr = f' class="{cls}"' if cls else ""
    return f'<a{attr} href="{gh}{path}">{text}</a>'


def diff_html(d):
    out = []
    for line in d.splitlines():
        c = esc(line)
        if line.startswith(("+++", "---")):
            out.append(f'<span class="df">{c}</span>')
        elif line.startswith("@@"):
            out.append(f'<span class="dh">{c}</span>')
        elif line.startswith("diff --git"):
            out.append(f'<span class="dg">{c}</span>')
        elif line.startswith("+"):
            out.append(f'<span class="da">{c}</span>')
        elif line.startswith("-"):
            out.append(f'<span class="dr">{c}</span>')
        else:
            out.append(c)
    return "\n".join(out)


def render_commit(c, gh, maxtotal):
    w = max(2, round(56 * (c.add + c.rem) / maxtotal))
    aw = round(w * c.add / (c.add + c.rem)) if c.add + c.rem else 0
    hash_ = link(gh, f"/commit/{c.full_hash}", c.short_hash, "hash")
    badge = '<span class="badge">agent-built</span>' if c.agent else ""
    marked = read_this_one(c.full_hash)
    mark = '<span class="mark">read this one</span>' if marked else ""
    closes = " ".join(link(gh, f"/issues/{n}", f"#{n}", "issue") for n in c.closes)
    flist = "".join(
        f'<tr><td class="fp">{esc(f)}</td><td class="fa">+{a}</td><td class="fr">−{r}</td></tr>'
        for f, a, r in c.files
    )
    if c.diff:
        dsec = (
            f'<details class="dwrap"><summary>diff · +{c.add} −{c.rem}</summary>'
            f'<pre class="diff">{diff_html(c.diff)}</pre></details>'
        )
    else:
        read_link = link(gh, f"/commit/{c.full_hash}", "read it on GitHub")
        where = f" — {read_link}" if gh else ""
        dsec = f'<p class="skip">Diff skipped for size ({c.add + c.rem} changed lines){where}.</p>'
    bodyp = (
        f'<p class="cbody">{esc(c.body).replace(chr(10) + chr(10), "</p><p class=cbody>").replace(chr(10), " ")}</p>'
        if c.body
        else ""
    )
    preview = (
        f'<span class="preview">{esc(c.body)}</span>'
        if c.body
        else '<span class="preview nobody">(no description)</span>'
    )
    return f'''<details class="commit{" marked" if marked else ""}" data-dt="{c.date}" data-day="{c.date[:10]}"><summary>
<span class="lhs"><span class="subj">{esc(c.subject)}</span>
<span class="meta">{hash_} <span class="when">{c.date}</span>{mark}{badge}{closes}
<span class="bar"><i class="ba" style="width:{aw}px"></i><i class="br" style="width:{w - aw}px"></i></span>
<span class="counts">+{c.add} −{c.rem}</span></span></span>
{preview}</summary>
{bodyp}<table class="files">{flist}</table>{dsec}</details>'''


def render_repo(commits, gh):
    maxtotal = max(c.add + c.rem for c in commits) or 1
    days = {}
    for c in commits:
        days.setdefault(c.date[:10], []).append(c)
    parts = []
    for day, cs in days.items():
        parts.append(
            f'<h2 class="day" data-day="{day}">{datetime.date.fromisoformat(day).strftime("%A, %B %-d")}</h2>'
        )
        parts.extend(render_commit(c, gh, maxtotal) for c in cs)
    return "".join(parts)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    out_path, roots, positional = OUT, ROOTS, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--out":
            i += 1
            out_path = Path(argv[i])
        elif a == "--roots":
            i += 1
            roots = [Path(p) for p in argv[i].split(",") if p]
        else:
            positional.append(a)
        i += 1
    range_arg = positional[0] if positional else "7d"

    tabs, panes = [], []
    for repo in roots:
        name = repo.name
        try:
            commits = collect(repo, range_arg)
        except (
            CmdError
        ) as e:  # shown, never read as an empty repo or another branch's commits
            tabs.append(
                f'<button class="tab zero" data-pane="{name}">{name} <span class="tn">!</span></button>'
            )
            panes.append(
                f'<section class="pane" id="pane-{name}" hidden>'
                f'<p class="sub"><b>{esc(name)}: cannot list what landed.</b> {esc(str(e))}</p></section>'
            )
            continue
        if not commits:
            continue
        nagent = sum(1 for c in commits if c.agent)
        tabs.append(
            f'<button class="tab" data-pane="{name}">{name} '
            f'<span class="tn">{len(commits)}</span></button>'
        )
        panes.append(
            f'<section class="pane" id="pane-{name}" hidden>'
            f'<p class="sub">{len(commits)} commits, <b>{nagent} agent-built</b> · '
            f"+{sum(c.add for c in commits)} −{sum(c.rem for c in commits)} lines</p>"
            f"{render_repo(commits, github_base(repo))}</section>"
        )
    if not tabs:
        print(
            f"no commits in range '{range_arg}' in any workspace repo; page not written"
        )
        return 1
    body = f"""<p class="range">range: {esc(range_arg)} · generated {datetime.datetime.now():%Y-%m-%d %H:%M} ·
show last <span class="ages"><button class="age" data-days="1">24h</button><button
class="age" data-days="2">2d</button><button class="age" data-days="3">3d</button><button
class="age" data-days="0">all</button></span></p>
<nav class="tabs">{"".join(tabs)}</nav>
{"".join(panes)}"""
    body += SCRIPT
    page = pagelib.page(
        title="Landed",
        kicker="",
        h1="Landed",
        lede="",
        body=body,
        extra_css=PALETTE,
    )
    out_path.write_text(page)
    pagelib.copy_assets(out_path.parent)
    print(f"{out_path} · {len(tabs)} repo tabs · {len(page)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
