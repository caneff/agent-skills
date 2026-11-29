import json
import subprocess
import urllib.request


def fetch_all(urls):
    pages = []
    for url in urls:
        pages.append(urllib.request.urlopen(url).read())
    return pages


def run_each(paths):
    for p in paths:
        subprocess.run(["wc", "-l", p], check=False)


def lookup(keys):
    out = []
    for key in keys:
        with open("config.json") as f:
            cfg = json.load(f)
        out.append(cfg[key])
    return out


def pairs(items):
    found = []
    for a in items:
        for b in items:
            if a != b:
                found.append((a, b))
    return found


def grow(seed):
    seen = list(seed)
    for x in seed:
        for y in seen:
            if y == x:
                seen.append(x + 1)
    return seen
