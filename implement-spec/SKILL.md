---
name: implement-spec
description: "Says how a sliced spec is run: `drain --repo <checkout> --anchor <spec>`."
disable-model-invocation: true
---

A spec runs through `drain`:

```
drain --repo <checkout> --anchor <spec>
```

It needs slices first: sub-issues of the spec, filed by `/to-tickets`. `drain`'s
rules for it are in `drain/CONTRACT.md` § A spec parent. This directory
holds the finish worker's brief ([`references/finish.md`](references/finish.md))
and the run-file and frontier readers `drain` imports.
