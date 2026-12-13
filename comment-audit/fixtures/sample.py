"""Upload client (spec #412, decision 3): callers queue a failed path for the nightly rerun, so this raises."""
import time  # noqa: F401


class UploadError(Exception):
    pass


def upload(path):
    # see #88
    tries = 0
    while tries < 3:
        tries += 1  # increment tries
        if _send(path):
            return path
    raise UploadError(path)


def _send(path):
    return True


def backoff(delay):
    # time.sleep rejects a negative delay, so clamp the jitter at zero
    time.sleep(max(0, delay))


def remote_name(path):
    # the storage gateway truncates names over 64 characters, so cut them here
    return path[:64]
