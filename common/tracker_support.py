"""What `tracker_test.py` and `tracker_write_test.py` share."""
# test-only: the tracker suites' shared helpers

NONE_SECTION = "## Blocked by\n\n- None \u2014 can start immediately.\n"


def issue(n, labels=(), **extra):
    return {
        "number": n,
        "title": f"t{n}",
        "state": "open",
        "body": "",
        "assignees": [],
        "labels": [{"name": x} for x in labels],
        **extra,
    }


def recording(answers=None):
    calls = []

    def run(args, **kw):
        calls.append((list(args), kw))
        return (answers or {}).get(args[0], "")

    return calls, run
