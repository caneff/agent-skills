"""The page drawn from what the real server sends: `/` over HTTP, its embedded state, and
page.mjs mounted on it in jsdom. The other suites test each half against a hand-written
state, so only this one fails when the two disagree about a field.

Blind to layout (jsdom draws nothing: one-line rows at 1366 px, colours, the flash), to the
speed on real job folders, and to a real drain, real `gh` and real `job-run`."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from board_testlib import blocked_by, label, stamp

NODE = shutil.which("node")  # before the fixture world narrows PATH
REPO = Path(__file__).resolve().parents[1]
DRAW = """
import { JSDOM } from "jsdom";
import { mount } from "./page.mjs";
const base = process.argv[1];
const dom = new JSDOM(await (await fetch(base + "/")).text(), { url: base + "/" });
const doc = dom.window.document;
let asked = 0;
class Stream { constructor() { this.readyState = 1; } close() {} }
mount(doc, async () => { asked += 1; throw new Error("no request"); },
  { EventSourceCtor: Stream, setTimer: () => {}, setTick: () => {} });
const text = (el) => el?.textContent.replace(/\\s+/g, " ").trim() ?? null;
const rows = () => [...doc.querySelectorAll("#repos tbody tr.row")].map((tr) => ({
  repo: tr.dataset.repo, pill: text(tr.querySelector(".pill")), text: text(tr) }));
const out = { summary: text(doc.querySelector("#summary")), rows: rows(),
  cards: [...doc.querySelectorAll("#needs-you .card")].map(text),
  links: [...doc.querySelectorAll("#needs-you .card a")].map((a) => a.href),
  footer: text(doc.querySelector("#idle-footer")) };
doc.querySelector('tr.row[data-repo="alpha"]').click();
const detail = doc.querySelector("tr.detail");
out.detail = { step: text(detail.querySelector(".step.lit")), why: text(detail.querySelector(".why")),
  done: [...detail.querySelectorAll(".done")].map(text),
  buttons: [...detail.querySelectorAll("button")].map(text) };
out.asked = asked;
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module", autouse=True)
def jsdom_installed():
    """jsdom is in node_modules only once the installer ran. It holds a lock, so a suite
    installing at the same time is waited for, not read half-finished (#3149). Module
    scope runs it before `world` narrows PATH, so npm is still found."""
    boot = subprocess.run(
        [
            sys.executable,
            str(REPO / "common" / "scratch_run.py"),
            "install",
            str(REPO),
            "600",
        ],
        capture_output=True,
        text=True,
        timeout=660,
    )
    assert boot.returncode == 0, boot.stderr


def test_the_page_draws_the_servers_own_state_with_no_request(world, get):
    pr = "https://github.com/o/alpha/pull/"
    world.issues(
        "alpha",
        [
            {
                "labels": label("needs-triage"),
                "blockedBy": blocked_by(),
                "assignees": [],
            },
        ],
    )
    world.drain(
        "drain-alpha",
        world.repos["alpha"],
        [
            (stamp(0.05), "bundle started: #1 First thing  pane alpha-1"),
            (stamp(0.04), f"bundle ended: #1  merged  {pr}11  abc"),
            (stamp(0.04), "bundle started: #2 Second thing  pane alpha-2"),
            (
                stamp(0.03),
                f"bundle ended: #2  handed to Chris: look at {pr}12 then `! gh pr merge 12 --repo o/alpha --squash`",
            ),
            (stamp(0.002), "bundle started: #3 Third thing  pane alpha-3"),
            (stamp(0.001), "step: PR checks alpha-3"),
        ],
        alive="alive",
    )
    get()  # the counts are in, so beta folds and the first state carries them
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", DRAW, f"http://127.0.0.1:{get.port}"],
        cwd=Path(__file__).resolve().parent,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    drawn = json.loads(done.stdout)
    assert drawn["summary"].startswith("1running0queued0stalled")
    assert [(r["repo"], r["pill"]) for r in drawn["rows"]] == [("alpha", "running")]
    assert (
        "checks" in drawn["rows"][0]["text"]
        and "#3 Third thing" in drawn["rows"][0]["text"]
    )
    assert drawn["footer"].startswith("1 idle: beta")
    assert len(drawn["cards"]) == 1
    assert (
        "alpha #2" in drawn["cards"][0]
        and "PR #12" in drawn["cards"][0]
        and "http" not in drawn["cards"][0]
        and "! " not in drawn["cards"][0]
    )
    assert f"{pr}12" in drawn["links"]
    assert drawn["detail"]["step"] == "checks"
    assert drawn["detail"]["why"].startswith("Waiting on the PR's checks")
    assert drawn["detail"]["done"] == [
        "PR #12 · #2 Second thing (handed)",
        "PR #11 · #1 First thing",
    ]
    assert drawn["detail"]["buttons"] == ["Triage"]  # a running drain offers no Drain
    assert drawn["asked"] == 0
