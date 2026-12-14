"""Rules: target.md "Build" and `target.md` "Gate mode".

The list item is target.md, "Name collision", and the rest wraps at target.md
"A wrapped lead-in"
"""


def f():
    """The quote block's is target.md "Quoted lead"
    """
    # A string is data: the pointer below is not in a comment.
    return 'target.md "Gone"', "target.md", "Gone"


class X: """See target.md § Build"""


def g(): """Reads target.md "Build"."""  # trailing: nothing


def h():
    r"""Raw, target.md § Build"""
