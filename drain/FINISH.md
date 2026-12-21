# A spec's finish

Read when every slice of a spec has landed on `spec-<n>`. The worker's brief is
`implement-spec/references/finish.md`; the spec is an ordinary bundle of one on the branch
`spec-<n>` ([`CONTRACT.md`](CONTRACT.md)), except:

- Drain writes the brief and waits for a slot itself, since `implement-dispatch` prepares tickets
  only. The worker runs on `sonnet`.
- Its PR goes to the default branch and must close the spec and every open slice, and nothing
  else, past `--bundle-max`.
- It counts as one ticket toward `--max`: each slice counted when it landed.
- A `drain bundle: <spec>` note after the spec's anchor note says it was started, so the next
  drain resumes it and never starts a second.
- A failure or a question hands Chris the spec alone; its landed slices stay `in-progress`.
  Readied again, the finish starts afresh from `origin/spec-<n>`.
