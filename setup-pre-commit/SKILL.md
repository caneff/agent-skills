---
name: setup-pre-commit
disable-model-invocation: true
description: Set up Husky pre-commit hooks with lint-staged (Prettier) and type checking in the current repo, with tests and the build in the merge gate.
---

# Setup Pre-Commit Hooks

**Scope: JS/TS repos only** (Husky is a JS-ecosystem tool). For a Python repo,
use `setup-python-repo` instead.

**Hook budget: 10 seconds.** The hook runs on every commit, so it holds only
fast checks. Tests and the build run in the merge gate (step 7).

## What This Sets Up

- **Husky** pre-commit hook
- **lint-staged** running Prettier on all staged files
- **Prettier** config (if missing)
- **typecheck** in the pre-commit hook, when it fits the budget
- A **merge gate** that runs typecheck, tests and the build

## Steps

### 1. Detect package manager

Check for `package-lock.json` (npm), `pnpm-lock.yaml` (pnpm), `yarn.lock` (yarn), `bun.lock` or the older `bun.lockb` (bun). Use whichever is present. Default to npm if unclear.

### 2. Install dependencies

Install as devDependencies:

```
husky lint-staged prettier
```

### 3. Initialize Husky

```bash
npx husky init
```

This creates `.husky/` dir and adds `prepare: "husky"` to package.json.

### 4. Create `.husky/pre-commit`

Write this file (no shebang needed for Husky v9+):

```
npx lint-staged
npm run typecheck
```

**Adapt**: Replace `npm` with detected package manager. If repo has no `typecheck` script in package.json, omit that line and tell the user.

### 5. Create `.lintstagedrc`

```json
{
  "*": "prettier --ignore-unknown --write"
}
```

### 6. Create `.prettierrc` (if missing)

Only create if no Prettier config exists. Use these defaults:

```json
{
  "useTabs": false,
  "tabWidth": 2,
  "printWidth": 80,
  "singleQuote": false,
  "trailingComma": "es5",
  "semi": true,
  "arrowParens": "always"
}
```

### 7. Declare the merge gate

The merge gate is the command `AGENTS.md`'s `## End-to-end seam` section names
(`~/.agents/skills/flow/claude/WORKFLOW.md` § CI). Add this section to
`AGENTS.md`, or add the missing commands to the `**Seam**` line it already has:

```markdown
## End-to-end seam

- **Seam**: `npm run typecheck && npm run test && npm run build`
- **Blind to**: anything a person sees using the program that no test asserts
```

Use the detected package manager and drop each script package.json lacks,
telling the user which. With no `test` and no `build` script and no typecheck,
declare no section and say the repo has no merge gate.

**Done when:** the `**Seam**` line names every typecheck, test and build script
the repo has, and
`python3 ~/.agents/skills/implement/selector_check.py command --root .` exits 0.
A repo with none of the three has nothing to check.

### 8. Verify

- [ ] `.husky/pre-commit` exists
- [ ] `.lintstagedrc` exists
- [ ] `prepare` script in package.json is `"husky"`
- [ ] `prettier` config exists
- [ ] Run `npx lint-staged` to verify it works
- [ ] `time sh .husky/pre-commit` with one file staged is within the budget; when
      typecheck puts it over, delete the typecheck line from the hook (the merge
      gate still runs it)

### 9. Commit

Stage all changed/created files and commit with message: `Add pre-commit hooks (husky + lint-staged + prettier)`

This will run through the new pre-commit hooks — a good smoke test that everything works.

## Notes

- Husky v9+ doesn't need shebangs in hook files
- `prettier --ignore-unknown` skips files Prettier can't parse (images, etc.)
- The pre-commit runs lint-staged first (fast, staged-only), then the full typecheck
