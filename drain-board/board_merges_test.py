"""Merged today across a drain's restart: `job-run` empties the progress file, the board
remembers what it saw merge."""

import json
import threading
import time

import board_merges
import board_server
from board_api_test import row, stamp
from board_testlib import counted_state

MERGED = "bundle ended: #{n}  merged  https://github.com/o/r/pull/{n}  abc"


def merged_today(port):
    state = counted_state(port)
    return state["summary"]["merged_today"], row(state, "alpha")["view"]["merged_today"]


def serve():
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def test_a_second_drain_of_the_day_keeps_the_first_ones_merges(world):
    world.drain("drain-alpha", world.repos["alpha"], [], alive="alive")
    progress = world.jobs / "drain-alpha" / "progress"
    progress.write_text("".join(f"{stamp(0)} {MERGED.format(n=n)}\n" for n in (1, 2)))
    server, port = serve()
    assert merged_today(port) == (2, 2)
    progress.write_text("")  # what job-run does when the drain starts again
    assert merged_today(port) == (2, 2)
    progress.write_text(f"{stamp(0)} {MERGED.format(n=3)}\n")
    assert merged_today(port) == (3, 3)
    server.shutdown()
    server, port = serve()  # and a board restart keeps them
    assert merged_today(port) == (3, 3)
    server.shutdown()


def test_old_merges_are_dropped_and_an_unreadable_file_is_no_merges(world):
    now = int(time.time())
    target = board_merges.merges_file()
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"/r/a": [[now - 60, [1]], [now - 3 * 86400, [2]]]}))
    assert board_merges.remember([], now) == {"/r/a": {(now - 60, (1,))}}
    assert json.loads(target.read_text()) == {"/r/a": [[now - 60, [1]]]}
    for junk in ("{not json", "[]", '{"/r/a": 5}', '{"/r/a": [["x", [1]]]}'):
        target.write_text(junk)
        assert board_merges.remember([], now) == {}, junk
