# A seam manifest file in place of the AGENTS.md seam section

A repo declares its end-to-end seam in the `## End-to-end seam` section of
its `AGENTS.md`, as Markdown bullets. There is no separate machine-readable
manifest (`.agent-seam.toml` or similar), and none is planned.

## Why this is out of scope

The request rested on `closing_ticket.py` and `selector_check.py` misreading
the section across five repos. Nearly all of those friction-log entries were
one bug: `closing_ticket.py` quoted the whole `**Seam**` bullet, command and
following paragraphs, as the seam command. #2049 fixed it on 2026-11-28. The
log's last entry for it is dated 2026-11-30, and there has been none since.

A manifest would move the seam declaration out of the file agents and people
already read, in every repo, and add a second place that can disagree with
the prose around it. With the parsing bug fixed there is no remaining failure
to pay for that.

This is worth reopening if the section is misread again in a way that is not
a single fixable bug: two or more distinct parsing failures after 2026-12-11.

## Prior requests

- #2358: "Evaluate .agent-seam.toml, test-count floor, and cgroup/perf gates" (part 1)
