"""Entry point: import from here, never from a `_` module in this package."""

from ._impl import join_words

__all__ = ["greeting"]


def greeting(name: str) -> str:
    """A greeting for `name`, however it is spaced or cased."""
    return join_words("Hello", name.strip().title())
