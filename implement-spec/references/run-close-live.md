# The run-close live step

One step, written once, that `drain` (`drain/SKILL.md` § On completion),
`/implement` (`implement/references/merge.md` § The merge step 7) and
`/implement-spec`
(`implement-spec/references/finish.md` § The closing report) each run before
they call a
run green (#2296). A run that merged work and never looked at the live layer
has reported a 10/10 over broken-looking shots before.

**Run it only when the run merged something.** A run that merged nothing says
"live layer not run: nothing merged". A repo with no declared live layer gets
no ask and no run: say "no live layer declared", and under it list every owed
live check (step 1 names them) as owed by hand, ticket by ticket (#2331;
nothing else records them). The layer is declared in the repo's
`AGENTS.md` § End-to-end seam, as a layer above its merge seam: `./e2e.sh` in
twitch-rules-scroller (#1392).

1. **Run the layer** once per run, after the last merge, on merged `main` (in
   the primary checkout, after `git pull --ff-only`), with the owed live
   checks: the "Live check after merge" items of the tickets the run merged,
   and every `deploy: Still owed, by eye:` line a merge's deploy carried
   (`implement/references/merge.md` § The merge step 7).
2. **Open `scenes.html` and look at every board box.** Where the repo
   delivers its screenshot batches as one durable `scenes.html` page
   (twitch-rules-scroller), open that page and judge each board box on its
   own, per
   `~/.agents/skills/flow/claude/VISUAL-INSPECTION.md` § Judging visual work.
   A green log is not that look. A box that is blank, solid, misplaced or
   unlike its siblings is red, whatever the run printed. A run is not called
   green before every box has been looked at.
3. **Needs no go only where the repo says so.** Where the repo's
   `AGENTS.md` says a virtual-monitor run needs no go (twitch-rules-scroller,
   ruled 2026-11-09, spec #1131), it needs none. The report then ends with an
   ask for Chris's go only when an owed check needs `--main-monitor`, or
   `--cursor-bench`, which implies it; run that check on his go, never on a
   guess. A repo that declares a live layer but
   carries no such ruling gets no run on a guess either: the report ends with
   an ask for Chris's go, and the layer runs on it.
4. **Red** gets a fix or revert ticket, and the report says so before it
   closes.
5. **Exit 75 is not red** (`drain/SKILL.md` § The seam's exit codes): the run
   was refused for a reason the environment causes, such as OBS on air. Say
   "live layer not run: <its last line>", list each merged ticket's owed live
   checks under it as still owed (nothing else records them), file nothing
   and do not retry. A layer's own merge-time gate (`live-switch-gate.mjs` in
   twitch-rules-scroller, #1459) runs inside the seam, so its 75 is the PR's
   `deferred:` note, not this step's.
