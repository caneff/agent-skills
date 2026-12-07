---
name: to-spec
description: Turn the current conversation into a spec and publish it to the project issue tracker — synthesis of what you've already discussed, with no interview beyond one check on the test seams.
---

Write a spec only when the work needs more than one session. Otherwise write a single ticket (`/file-ticket`) and stop: a spec that one session can build is a ticket with extra steps.

This skill takes the current conversation context and codebase understanding and produces a spec. Do NOT interview the user — just synthesize what you already know. There are two exceptions. One is the single check on the test seams in step 2. The other: when exploring the repo shows that the feature already exists, or that it works differently from what the conversation assumed, publish nothing and report both sides to the user: what the conversation says and what the code does, with the file. Which one is right is the user's call, so a spec written over the difference would decide it for them.

The issue tracker and triage label vocabulary should have been provided to you — run `/setup-matt-pocock-skills` if not.

## Process

1. Explore the repo to understand the current state of the codebase, if you haven't already. Use the project's domain glossary vocabulary throughout the spec, and respect any ADRs in the area you're touching.

2. Sketch out the seams at which you're going to test the feature. Existing seams should be preferred to new ones. Use the highest seam possible. If new seams are needed, propose them at the highest point you can. The fewer seams across the codebase, the better - the ideal number is one.

Check with the user, once, that these seams match their expectations.

3. Write the spec using the template below, then publish it to the project issue tracker. Apply both the project's `spec` triage label and `ready-for-agent` — the same gate every ticket carries. Plain `implement-dispatch` refuses a `spec`-labelled issue, so it goes to `/implement-spec` instead of an ordinary agent building it unsliced. If a tracker with labels has no `spec` label, create it first (`gh label create spec --repo <owner>/<repo>` on GitHub). If that fails, publish nothing and report the error: a spec marked ready without `spec` is built unsliced, and an issue is never left without a routing label. A local-markdown tracker has no labels: the file name `spec.md` marks the spec, and its `Status:` line reads `ready-for-agent`.

<spec-template>

## Problem Statement

The problem that the user is facing, from the user's perspective.

## Solution

The solution to the problem, from the user's perspective.

## User Stories

A numbered list of user stories covering every actor and behaviour the feature touches. Each user story should be in the format of:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

## Implementation Decisions

A list of implementation decisions that were made. This can include:

- The modules that will be built/modified
- The interfaces of those modules that will be modified
- Technical clarifications from the developer
- Architectural decisions
- Schema changes
- API contracts
- Specific interactions

Name the files and hub files the change touches. Do NOT include line numbers or code snippets. They end up outdated very quickly.

Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it within the relevant decision and note briefly that it came from a prototype. Trim to the decision-rich parts — not a working demo, just the important bits.

## Testing Decisions

A list of testing decisions that were made. Include:

- A description of what makes a good test (only test external behavior, not implementation details)
- Which modules will be tested
- Prior art for the tests (i.e. similar types of tests in the codebase)
- Any live or by-eye check the user asked for, written as a "Live check after merge" item naming the behaviour it checks. `/to-tickets` puts it on the slice that makes that behaviour true; the run close reads only items in that form (`~/.agents/skills/implement-spec/references/run-close-live.md`)

## Out of Scope

A description of the things that are out of scope for this spec.

## Further Notes

Any further notes about the feature.

</spec-template>
