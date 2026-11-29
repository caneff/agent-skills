import json
import os

from app import main


def test_api_url(monkeypatch):
    monkeypatch.setenv("REGION", "eu-west-1")
    os.environ["API_URL"] = "http://x"
    assert main.api_url() == "http://x"


def test_live_case():
    with open("tests/fixtures/live_case.json") as f:
        assert json.load(f)["ok"]
