import os, unittest  # noqa: E401


def test_passes():
    assert os.sep and unittest.TestCase is not None
