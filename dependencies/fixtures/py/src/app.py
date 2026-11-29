import numpy
import requests


def run():
    return requests.get("https://example.com"), numpy.zeros(1)
