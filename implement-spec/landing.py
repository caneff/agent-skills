"""A landing's tail: what its worker is still owed, and whether cleanup may
run yet. Why: `references/merge-tail.md`.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from holds import LoopError, key_of


def questions(clump, outstanding):
    """The worker questions still unanswered for this clump, checked before
    anything is ordered around them.

    A bare string is refused rather than iterated: `"is it ok?"` is ten
    characters, so it would read as ten outstanding questions and answer
    none of them — the same fail-closed rule `paths` applies one layer down.
    A question is one line, because each step prints as one.
    """
    if (
        isinstance(outstanding, str)
        or not isinstance(outstanding, (list, tuple))
        or not all(isinstance(q, str) and q.strip() for q in outstanding)
    ):
        raise LoopError(
            f"clump #{key_of(clump)}: not a list of outstanding worker "
            f"questions: {outstanding!r}"
        )
    for question in outstanding:
        if "\n" in question or "\r" in question:
            raise LoopError(
                f"clump #{key_of(clump)}: a question is one line, and this "
                f"one is not: {question!r}"
            )
    return list(outstanding)


def landing_steps(clump, outstanding=()):
    """A landing's tail, listed **answer**, **merge**, **cleanup**. Every
    answer lands before cleanup; the merge may come before or after it.

    Cleanup is the last act because cleanup is what closes the worker's
    pane. A controller once merged, ran `merge-cleanup`, and then sent the
    ruling its worker had asked for in good faith — to an agent that no
    longer existed. Answering before the *merge* is not the rule and would
    write the same bug in a new place: a question answered between merge
    and cleanup is answered, and one answered after cleanup is lost. Why,
    with the rest of the merge tail: `references/merge-tail.md`.
    """
    return [
        {"step": "answer", "agent": clump["agent"], "question": q}
        for q in questions(clump, outstanding)
    ] + [{"step": "merge"}, {"step": "cleanup"}]


def cleanup_ready(clump, outstanding=()):
    """True when nothing is owed this clump's worker, or the refusal naming
    what is — the gate immediately before `merge-cleanup`.

    It names the agent and the questions, not just the count: a controller
    that hits this refusal has to *send* the answers, and a refusal it has
    to go looking behind is a refusal it works around.
    """
    owed = questions(clump, outstanding)
    if owed:
        raise LoopError(
            f"clump #{key_of(clump)}: {clump['agent']} is still owed an "
            f"answer to "
            + "; ".join(repr(q) for q in owed)
            + " — cleanup closes its pane, so the answer goes first"
        )
    return True
