# Tool Guidance

- `create-visual-plan`: start one structured visual plan per agent task/run, or
  import an existing text plan by passing `planText`; `content` may include no
  visual surface, canvas only, or canvas + prototype.
- `create-ui-plan`: start a UI-first plan when the work is primarily product UI.
- `create-prototype-plan`: start a prototype-first plan with a functional top
  review surface. If the interaction itself must also be high fidelity, set each
  screen's `renderMode` to `design` and pass scoped styles through `css`;
  otherwise use `create-plan-design` for design-first review.
- `create-plan-design`: start a full-fidelity branded Design-tab plan with an
  optional matching Prototype tab.
- `convert-visual-plan-to-prototype`: convert an existing HTML wireframe canvas
  into a prototype plan.
- `create-visual-questions`: use only when the user explicitly asks for a visual
  intake questionnaire, not as `/visual-plan` preflight.
- `update-visual-plan`: revise content, status, or comments with targeted
  `contentPatches` (see `SKILL.md` Core Workflow steps 6-7). Use
  `set-visual-render-mode` with `renderMode: "design"` when promoting an
  existing plan to high fidelity, together with deliberate screen HTML/CSS;
  render mode alone only removes sketch treatment. `replace-blocks` and full
  `content` replacement require `expectedUpdatedAt` from a fresh
  `get-visual-plan` call.
- `read-visual-plan-source`: read the normalized plan as `plan.mdx`,
  optional `canvas.mdx`, optional `.plan-state.json`, and JSON.
- `patch-visual-plan-source`: apply granular MDX AST patches by stable block,
  artboard, annotation, component, or wireframe-node id. Prefer those targeted
  operations; `replace-file` requires `expectedUpdatedAt` from a fresh
  `get-visual-plan` call.
- `import-visual-plan-source`: create or replace a plan from an MDX folder.
- `get-visual-plan`: read the current structured plan, exported HTML,
  annotations, and `plan.updatedAt`; it also returns the MDX folder for source
  workflows. Re-read immediately before a destructive write for its concurrency
  fence and again after every write to verify persisted state.
- `get-plan-feedback`: read unconsumed human feedback (`SKILL.md` Core Workflow step 5 says when); it
  returns grouped threads, exact anchor details, expected resolver, and recent
  review-event payloads so agents can act only on the comments meant for them.
- `get-plan-blocks`: resolve block tags before authoring — do not memorize tags;
  call this first to get the authoritative tag names, required fields, and prop
  shapes from the live block registry.
- `export-visual-plan`: export HTML, Markdown fallback, structured JSON, and MDX
  files for repo check-in.

When the user critiques a plan's look or structure, fix the renderer or this
skill — never hand-edit one stored plan. Turn feedback into better guidance.
