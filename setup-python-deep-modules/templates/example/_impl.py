"""Private: the underscore keeps every import from outside the package out."""


def join_words(*words: str) -> str:
    return " ".join(word for word in words if word)
