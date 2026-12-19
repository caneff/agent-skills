Read from `GRILLING.md` § Name each finding's backend.

# Naming each finding's backend

Applies only when the sweep ran with a second opinion, which is when
`collection/agy/` exists beside `collection/`. A sweep with no
`collection/agy/` is grilled exactly as the rest of this file says, with no
label and no extra read.

Read each audit's agy findings from `collection/agy/<audit>/findings.jsonl`
beside `collection/<audit>/findings.jsonl`. `collection/agy/outcomes.json`
holds each audit's agy status. Only an audit whose status gave a report
(`done`, or `reused` for a cached one) has agy findings to read; any other
status leaves that audit's findings as Claude-only, and you say the status
once when you open that audit.

Take the three lists from the audit's second-opinion cell on the index row (the
lists "Both", "Claude only" and "agy only" under it on `collection/index.html`),
never from a comparison of your own. Label every finding you put to the user with its
list:

- `both`: **raised by both**.
- `claude_only`: **Claude only**.
- `agy_only`: **agy only**.

The label goes on each finding in the default mode, as the finding is put to
the user, and in the batch mode on each contested question and each line of
the biggest-improvements and applied-calls lists. A finding the batch mode
decides without asking is labelled where it is listed, not asked about.

An audit with no findings log has no comparison (the index cell says `not
compared: no findings log`). Read both audits' reports in
full (`GRILLING.md` § Grilling a report), and label each finding by whether the
other model's report names the same issue. When you cannot tell, label it with
the one model whose report you read it in.
