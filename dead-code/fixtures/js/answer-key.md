# Answer key — JavaScript

`knip --reporter json` run in `dead-code/fixtures/js/` (knip 6.49.0, pinned by
the root `package-lock.json`) reports three issues. Captured output, empty
keys dropped:

```json
[
 {
  "file": "orphan.js",
  "files": [
   {
    "name": "orphan.js"
   }
  ]
 },
 {
  "file": "page.js",
  "files": [
   {
    "name": "page.js"
   }
  ]
 },
 {
  "file": "lib.js",
  "exports": [
   {
    "name": "deadExport",
    "line": 5,
    "col": 17,
    "pos": 56
   }
  ]
 }
]
```

`audit_test.py` runs the real tool and checks the mechanical rows against
`answer-key.json`. The expected verdict for each, from the judgment pass:

| # | Symbol | File | Kind | Bucket | Reason |
|---|--------|------|------|--------|--------|
| 1 | `deadExport` | lib.js:5 | export | **dead** | Exported, imported nowhere, no string lookup of its name. |
| 2 | `orphan.js` | orphan.js | file | **dead** | Nothing imports it, no HTML or userscript header names it. |
| 3 | `page.js` | page.js | file | **dynamic** | `index.html` loads it with `<script type="module" src="page.js">`; knip does not read HTML, so it calls the file unused. Not dead. |

Tally: 2 dead, 1 dynamic, 0 unsure.
