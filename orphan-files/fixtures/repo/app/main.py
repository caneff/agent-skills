import os


def api_url():
    return os.environ["API_URL"]


def database_url():
    return os.environ["DATABASE_URL"]


def region():
    return os.environ.get("REGION", "us-east-1")


def retries(settings):
    return settings["retry_limit"]
