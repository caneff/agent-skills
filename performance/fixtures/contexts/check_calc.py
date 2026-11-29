import pytest

from calc import add, describe, scale


def test_add():
    assert add(1, 2) == 3


def test_scale():
    assert scale([1, 2], 3) == [3, 6]
    assert add(0, 0) == 0


@pytest.mark.parametrize("n", [-1, -2])
def test_describe_negative(n):
    assert describe(n) == "negative"


class TestDescribe:
    def test_positive(self):
        assert describe(1) == "non-negative"


def test_nothing_measured():
    assert True
