import json
import subprocess


def load(path):
    with open(path) as f:
        return json.load(f)


def load_many(paths):
    return [load(p) for p in paths]


def one_spawn(path):
    return subprocess.run(["wc", "-l", path], check=False)


def nested(rows, cols):
    return [(r, c) for r in rows for c in cols]
