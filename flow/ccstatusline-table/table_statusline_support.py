"""What the `table-statusline.py` suites share: the loaded script and the helpers
that drive it."""
# test-only: the table-statusline suites'

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "../../common"))
import fixture_identity

# the suites here take the `gemini_usage_fixtures` names from this module
sys.path.insert(0, str(HERE.parents[1] / "implement"))
from gemini_usage_fixtures import (  # noqa: F401
    CACHE_REL,
    cache,
    install_agy,
    stamp,
    token_path,
    write_agy_token,
)

LINE = HERE / "table-statusline.py"

spec = importlib.util.spec_from_file_location("table_statusline", LINE)
ts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ts)


def scrub_git_env(monkeypatch, tmp_path):
    """No live gitconfig or exported GIT_* reaches a test's git
    (CODING_STANDARDS.md rule 2)."""
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def plain(s):
    return ts.ANSI.sub("", s)


def cells(out):
    """The rendered table's data row, split into its stripped cell texts."""
    return [c.strip() for c in out.splitlines()[1].strip("│").split("│")]


def frame_top(color):
    """The escape a frame of `color` opens its top border with."""
    return ts.paint("╭", color).removesuffix("\x1b[0m")


def usage_line(i, c, w):
    return json.dumps(
        {
            "message": {
                "usage": {
                    "input_tokens": i,
                    "cache_read_input_tokens": c,
                    "cache_creation_input_tokens": w,
                }
            }
        }
    )


def git(cwd, *args):
    subprocess.run(
        ["git", "-C", str(cwd), *fixture_identity.c_args(), *args],
        check=True,
        capture_output=True,
    )


def render_raw(env, stdin_text, cwd):
    """The script as a process: its painted stdout, once it exited 0."""
    p = subprocess.run(
        [sys.executable, str(LINE)],
        input=stdin_text,
        env=env,
        capture_output=True,
        text=True,
        cwd=cwd,
    )
    assert p.returncode == 0, p.stderr
    assert not (Path(env["HOME"]) / "agy-called").exists(), "a render called agy"
    return p.stdout


def render(env, session, cwd):
    return plain(render_raw(env, json.dumps(session), cwd))


def run_main(monkeypatch, capsys, env, session, raw=None):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    payload = (raw if raw is not None else json.dumps(session)).encode()
    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(payload)})())
    ts.main()
    return plain(capsys.readouterr().out)


def raise_type_error(*a, **k):
    raise TypeError("bug")
