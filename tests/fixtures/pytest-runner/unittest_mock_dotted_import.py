import unittest.mock


def test_passes():
    assert unittest.mock.patch is not None
