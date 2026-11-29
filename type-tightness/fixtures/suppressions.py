import pytest

a: int = "x"  # type: ignore
b: int = "x"  # type: ignore[assignment]
c: int = "x"  # type: ignore[assignment]  # upstream stub is wrong until v2
d: int = "x"  # type: ignore  # stub is wrong
import os  # noqa
import sys  # noqa: F401
import re  # noqa: F401  re-exported for callers
# kept for the plugin loader
import json  # noqa: F401
x = call()  # pyright: ignore[reportGeneralTypeIssues]
text = "# noqa is only a word in this string"


@pytest.mark.skip
def test_bare_skip():
    pass


@pytest.mark.skip(reason="needs a live box")
def test_reasoned_skip():
    pass


@pytest.mark.xfail  # tracked in #123
def test_commented_xfail():
    pass


def test_runtime_skip():
    pytest.skip()
