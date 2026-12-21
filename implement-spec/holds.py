"""The error the spec-run readers raise."""


class LoopError(Exception):
    """A spec-run read could not be done as asked. One stderr line, never a
    traceback: a caller needs the reason it is refused, not a stack."""
