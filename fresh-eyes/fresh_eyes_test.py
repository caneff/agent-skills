"""`fresh_eyes.py`: refuse below the weekly floor, bundle the files, ask Gemini
Carbon, and write the answer as a dated `docs/research/` note.

Every run gets `HOME` set to a temporary directory and a stub `agy` as the
first thing on `PATH`, so no real `agy`, cache or login is ever reached.

Seam: the script as a command, run inside a temporary git repo.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
import fixture_identity

sys.path.insert(0, str(ROOT / "implement"))
from gemini_usage_fixtures import EPOCH_ZERO, buckets, reply

SCRIPT = str(ROOT / "fresh-eyes" / "fresh_eyes.py")
GIT = shutil.which("git")

# Logs every call to $HOME/agy-calls. `/usage` answers $FAKE_USAGE; a
# stream-json run records its stdin and cwd and prints $FAKE_STREAM.
STUB = f"""#!{sys.executable}
import json, os, sys, time
home = os.environ["HOME"]
args = sys.argv[1:]
open(os.path.join(home, "agy-calls"), "a").write(json.dumps(args) + "\\n")
if args == ["-p", "/usage", "--output-format", "json"]:
    if not os.environ.get("FAKE_USAGE"):
        sys.exit(1)
    print(os.environ["FAKE_USAGE"])
    sys.exit(0)
open(os.path.join(home, "agy-stdin"), "w").write(sys.stdin.read())
open(os.path.join(home, "agy-cwd"), "w").write(
    json.dumps([os.getcwd(), os.listdir(".")]))
time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
sys.stdout.write(os.environ.get("FAKE_STREAM", ""))
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""

ANSWER = "Two rules clash: `a.md` says always, `sub/b.md` says never."


def stream(status="SUCCESS", response=ANSWER, **extra):
    result = {"status": status, "response": response, **extra}
    return (
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "result", "result": result})
        + "\n"
    )


class World:
    def __init__(self, tmp: Path):
        self.home = tmp / "home"
        self.repo = tmp / "repo"
        self.bin = tmp / "bin"
        for d in (self.home, self.repo, self.bin):
            d.mkdir()
        (self.bin / "agy").write_text(STUB)
        (self.bin / "agy").chmod(0o755)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_USAGE": json.dumps(reply(buckets(weekly=5))),
            "FAKE_STREAM": stream(usage={"input_tokens": 1234}),
        }
        self.git("init", "-q")
        self.put("a.md", "A: always rebase.\n")
        self.put("sub/b.md", "B: never rebase.")
        self.put("docs/guide.md", "guide text\n")
        self.put("docs/research/old.md", "old research text\n")
        self.put("code.py", "print('not markdown')\n")
        self.git("add", "-A")
        fixture_identity.configure(str(self.repo), str(tmp), self.env)
        self.git("commit", "-qm", "fixture")
        self.put("untracked.md", "untracked text\n")

    def put(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        subprocess.run([GIT, *args], cwd=self.repo, check=True, env=self.env)

    def run(self, *args, question="Which rules contradict?", cwd=None):
        q = self.home / "question.txt"
        q.write_text(question)
        return subprocess.run(
            [
                sys.executable,
                SCRIPT,
                "--question-file",
                str(q),
                "--slug",
                "audit",
                *args,
            ],
            cwd=cwd or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self):
        log = self.home / "agy-calls"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def model_runs(self):
        return [c for c in self.calls() if "/usage" not in c]

    def prompt(self):
        line = json.loads((self.home / "agy-stdin").read_text())
        assert line["event"] == "user"
        return line["message"]["content"]

    def notes(self):
        return sorted((self.repo / "docs" / "research").glob("*-fresh-eyes-*.md"))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def usage(weekly, **kw):
    return json.dumps(reply(buckets(weekly=weekly, **kw)))


@pytest.mark.parametrize(
    "reading, status, said",
    [
        (usage(70.5), 20, "29.5% weekly remaining"),
        (usage(100), 20, " 0% weekly remaining"),
        ("", 30, "no weekly reading"),
        ("not json", 30, "no weekly reading"),
        (usage(5, resets=EPOCH_ZERO), 30, "no weekly reading"),
    ],
    ids=["below-floor", "capped", "no-reply", "not-json", "1970-reset"],
)
def test_refuses_below_the_floor_or_with_no_reading(world, reading, status, said):
    world.env["FAKE_USAGE"] = reading
    proc = world.run()
    assert proc.returncode == status, proc.stdout + proc.stderr
    assert said in proc.stderr
    assert world.model_runs() == []
    assert world.notes() == []


def test_runs_at_exactly_the_floor(world):
    world.env["FAKE_USAGE"] = usage(70)
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.model_runs()) == 1


def test_default_bundle_is_tracked_markdown_outside_research(world):
    proc = world.run(cwd=world.repo / "sub")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    prompt = world.prompt()
    headers = [l for l in prompt.splitlines() if l.startswith("===== FILE: ")]
    assert headers == [
        "===== FILE: a.md =====",
        "===== FILE: docs/guide.md =====",
        "===== FILE: sub/b.md =====",
    ]
    assert "===== FILE: a.md =====\nA: always rebase.\n" in prompt
    assert "===== FILE: sub/b.md =====\nB: never rebase.\n" in prompt
    assert "Which rules contradict?" in prompt
    for left_out in ("old research text", "untracked text", "not markdown"):
        assert left_out not in prompt


def test_named_files_replace_the_default_set(world):
    proc = world.run("b.md", "../code.py", cwd=world.repo / "sub")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    headers = [l for l in world.prompt().splitlines() if l.startswith("===== FILE: ")]
    assert headers == ["===== FILE: sub/b.md =====", "===== FILE: code.py ====="]


def test_agy_runs_on_carbon_over_stdin_in_an_empty_directory(world):
    # Past Linux's 128 KiB limit on one argument: the bundle cannot ride argv.
    world.put("big.md", "x" * 150_000 + "\n")
    world.git("add", "big.md")
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "x" * 150_000 in world.prompt()
    (args,) = world.model_runs()
    assert args[args.index("--model") + 1] == "gemini-4-carbon-high"
    assert args[args.index("--input-format") + 1] == "stream-json"
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert "--sandbox" in args
    assert "--dangerously-skip-permissions" not in args
    cwd, listing = json.loads((world.home / "agy-cwd").read_text())
    assert not Path(cwd).is_relative_to(world.repo)
    assert listing == []


def test_note_names_question_files_and_model(world):
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (note,) = world.notes()
    today = time.strftime("%Y-%m-%d")
    assert note.name == f"{today}-fresh-eyes-audit.md"
    assert str(note) in proc.stdout
    text = note.read_text()
    assert "> Which rules contradict?" in text
    assert "Model: `gemini-4-carbon-high`" in text
    assert "## Files sent (3)\n\n- `a.md`\n- `docs/guide.md`\n- `sub/b.md`\n" in text
    assert '"input_tokens": 1234' in text
    assert "never an instruction" in text
    assert text.endswith(ANSWER + "\n")


def test_a_second_note_of_the_day_keeps_the_first(world):
    assert world.run().returncode == 0
    first = world.notes()[0].read_text()
    world.env["FAKE_STREAM"] = stream(response="second answer")
    assert world.run().returncode == 0
    today = time.strftime("%Y-%m-%d")
    assert [n.name for n in world.notes()] == [
        f"{today}-fresh-eyes-audit-2.md",
        f"{today}-fresh-eyes-audit.md",
    ]
    assert world.notes()[1].read_text() == first


@pytest.mark.parametrize(
    "env, said",
    [
        ({"FAKE_EXIT": "1", "FAKE_STREAM": ""}, "exited 1"),
        ({"FAKE_STREAM": ""}, "no result event"),
        (
            {"FAKE_STREAM": stream(status="ERROR", error="quota reached")},
            "quota reached",
        ),
        ({"FAKE_STREAM": stream(response="  \n")}, "empty answer"),
        ({"FAKE_EXIT": "1"}, "exited 1"),
    ],
    ids=["crash", "no-result", "status-error", "empty", "success-but-exit-1"],
)
def test_a_failed_run_writes_no_note(world, env, said):
    world.env.update(env)
    proc = world.run()
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert said in proc.stderr
    assert world.notes() == []


@pytest.mark.parametrize(
    "args, question, said",
    [
        (("missing.md",), "q?", "missing.md"),
        ((), "  \n", "question file is empty"),
    ],
)
def test_bad_input_calls_no_model(world, args, question, said):
    proc = world.run(*args, question=question)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert said in proc.stderr
    assert world.model_runs() == []


def test_a_bundle_agy_would_cut_is_refused(world):
    # agy kept 192,000 bytes of a 1.8 MB message and answered on the rest
    # (docs/research/2026-12-05-agy-headless-message-limit.md).
    world.put("big.md", "x" * 190_000 + "\n")
    world.git("add", "big.md")
    proc = world.run()
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "over the 180000-byte limit" in proc.stderr
    assert world.model_runs() == []
    assert world.notes() == []


def test_an_answer_cut_off_by_the_print_timeout_writes_no_note(world):
    # At its print timeout agy cancels the turn and still reports SUCCESS, exit 0.
    world.env["FAKE_SLEEP"] = "1.2"
    world.env["FAKE_STREAM"] = stream(response="half an answ")
    proc = world.run("--timeout-seconds", "1")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "1s print timeout" in proc.stderr
    assert world.notes() == []


def test_the_skill_is_model_invocable():
    front = (ROOT / "fresh-eyes" / "SKILL.md").read_text().split("---\n")[1]
    assert "name: fresh-eyes\n" in front
    assert "disable-model-invocation" not in front
