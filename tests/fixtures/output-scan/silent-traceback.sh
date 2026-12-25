#!/usr/bin/env bash
# One fixture per signature word, because the gate greps with `-m1`: one fixture
# printing all three would match on the first, and deleting either of the others
# from the set would go unnoticed.
echo "Traceback (most recent call last):"
echo "  File \"build.py\", line 12, in <module>"
echo "KeyError: 'version'"
exit 0
