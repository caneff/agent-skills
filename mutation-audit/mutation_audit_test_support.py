"""What the mutation-audit parser suite and run suite both build and read."""
# test-only: the mutation-audit suites' shared fixtures

import json
from pathlib import Path

JS_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "js"


def stryker_report(*statuses):
    mutants = [
        {
            "id": str(i),
            "mutatorName": "M",
            "status": s,
            "location": {
                "start": {"line": i + 1, "column": 1},
                "end": {"line": i + 1, "column": 2},
            },
        }
        for i, s in enumerate(statuses)
    ]
    return json.dumps(
        {
            "files": {
                "m.mjs": {"language": "javascript", "mutants": mutants, "source": ""}
            }
        }
    )
