#!/usr/bin/env bash
# A healthy suite that quotes a child checker's complaint and passes. All three
# signature words appear mid-line: only the column-0 anchor keeps it green.
echo "docs/agents/defect-classes.md:31: § Liveness says in not found in docs/agents/defect-classes.md"
echo "child checker printed FAIL and a Traceback, as this mutation requires"
echo "renamed heading rejected, as expected — the ERROR text above is the point"
echo "ok"
exit 0
