# Triage Labels

The skills speak in terms of six canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                                                                                |
| -------------------------- | -------------------- | ------------------------------------------------------------------------------------------------------ |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue                                                                |
| `needs-info`               | `needs-info`         | Needs grilling (our tickets) or more information from the reporter (outside issues) before it is built |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent                                                                |
| `ready-for-human`          | `ready-for-human`    | Specified, but a human builds it (a taste call, credentials, or work the owner writes)                 |
| `backlog`                  | `backlog`            | Real work, parked until scheduled                                                                      |
| `wontfix`                  | `wontfix`            | Will not be actioned                                                                                   |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the right-hand column to match whatever vocabulary you actually use.

## Codex forcing label

`needs-gemini` is not a triage role. On any ticket of a clump, it forces the review wave's Codex adversarial pass (`implement/SKILL.md` § The Codex pass) on a PR whose non-test, non-Markdown churn is under the size threshold, which would otherwise skip it. It bypasses the size check only: the kill switch, the reserve ceiling and the usage cap still skip the pass.
