import importlib

mock = importlib.import_module("unittest.mock")


def test_passes():
    assert mock.patch is not None
