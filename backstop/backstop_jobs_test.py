"""The backstop's job count: a stated input, refused when absent."""

from backstop_sandbox import read


def test_job_count_is_the_stated_input_and_required(sb):
    assert sb.run("green", jobs="3").returncode == 0
    assert read(sb.jobs_log).split() == ["jobs=3"]
    out = sb.run("green", jobs=None)
    assert out.returncode != 0 and "--jobs" in out.stderr
    assert "Traceback" not in out.stderr, out.stderr
    assert read(sb.jobs_log).split() == ["jobs=3"], (
        "no seam runs without a stated job count"
    )
