def add(a, b):
    return a + b


def scale(xs, k):
    out = []
    for x in xs:
        out.append(x * k)
    return out


def describe(n):
    if n < 0:
        return "negative"
    return "non-negative"
