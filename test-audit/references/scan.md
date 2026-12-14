# Pass one: the mechanical scan

`audit.py` and `audit.mjs` live one directory up, in the skill's own.

Pass one's smells, by the label each prints:

- **assertion-free test** — no assertion, or only a trivial one.
- **tautology** — a value asserted against itself.
- **mock-the-world** — many mocks, little real code.
- **interaction-only assertion** — every check is that a mock was called.
- **empty/skipped test** — an empty body, or a skip with no reason.
- **prose-assertion** — every assertion is that a prose file holds a string.
- **dead assertion in an expect-exception block** (`audit.py`) — a statement
  after the first call inside `with pytest.raises(...)` never runs, so it can
  never fail. Any statement counts, not only an `assert`: `with raises(E):
  setup(); target()` is a candidate too, and the judgment pass tells the setup
  that belongs outside the block from the target.
- **lost test (duplicate name)** — a second `def test_x` at the same module or
  class scope replaces the first (`audit.py`, reported at the shadowed
  definition, a `unittest.TestCase` class included); two `it`/`test` calls
  with a body in one `describe` of a vitest file with the same literal title
  (`audit.mjs`, reported at the repeat). `audit.mjs` looks only inside a
  `describe`, not at file scope. Vitest runs both tests of a repeated title,
  so there it is a naming defect the gate still treats as one.
- **lost test (uncollected class)** (`audit.py`) — a `Test*` class that defines
  `__init__` and a test method: pytest never collects it.
- **broad exception expectation** — `pytest.raises(Exception)` or
  `BaseException` with no `match=` (`audit.py`); `toThrow()` or `toThrowError()`
  with no argument, `.not` excluded (`audit.mjs`). It passes on the wrong
  error.
- **non-strict xfail** (`audit.py`) — `@pytest.mark.xfail` without
  `strict=True`, when the nearest pytest config does not set `xfail_strict`
  (or `strict_xfail`, or the umbrella `strict`). The test stays green whether
  the bug is fixed or not. The config is the first of `pytest.toml`,
  `.pytest.toml`, `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`,
  `setup.cfg` that configures pytest, walking up from the test file to the repo
  root; one that cannot be read counts as not strict. A non-literal `strict=`
  is not flagged. Decorators on a test function or a class are read; a
  module-level `pytestmark = pytest.mark.xfail` is not.
- **private-API access** — a test reaches past the public surface. Python
  (`audit.py`): `x._name` on a receiver other than `self` or `cls`, reported at
  the test, and `from mod import _name`, reported at the import; dunders such as
  `__class__` do not count. TS/JS (`audit.mjs`): `(x as any).name`, `x["_name"]`,
  or a member access on the line under `@ts-ignore` / `@ts-expect-error`; an
  `expect(...).toX` chain under one is not a member access. A candidate only:
  `sys._getframe` reads the same, and the judgment pass tells them apart.
- **stub asserted called** — the same mock gets a `return_value` or
  `side_effect` and is also checked with `assert_called*` or `.called`
  (`audit.py`; the stub set by assignment, `Mock(return_value=...)`, `with
  patch(..., return_value=...) as m` or `@patch(..., return_value=...)`); a
  `mockReturnValue` / `mockResolvedValue` / `mockRejectedValue` /
  `mockImplementation` mock, a `vi.fn(impl)`, `vi.mocked(fn)` or a
  `vi.spyOn(obj, "m")` spy given one, is also under `toHaveBeenCalled*`
  (`audit.mjs`, vitest). A stub built outside the test body, in a fixture or
  `beforeEach`, is not seen. `interaction-only assertion` needs
  every check to be a call check, so this mixed form, with a real outcome
  assertion beside it, gets through there.
- **vacuous loop assertion** — every assertion sits in a `for` (Python) or a
  `for...of` / `for...in` / `.forEach` (JS) over what the code under test
  returned, so an empty result runs none of them. An assertion outside such a
  loop, a length or non-empty check included, clears it, and so does
  `expect.hasAssertions()` / `expect.assertions(n)` and a loop over a literal, a
  call on literals only, or a name the test never assigns.

**JS/TS reach.** `audit.mjs` recognizes vitest and node:test — nothing else.
A file identifies as **vitest** by importing `vitest`, or by naming tests
(`describe`/`it`/`test`) and calling `expect`. A file identifies as
**node:test** by importing `node:test`, and only that way — `assert.*` alone
is not a signal, so a node:test file that reaches its runner some other way is
out of reach. A file it can't identify as one of those two is skipped, never
flagged, so a homegrown or non-standard harness doesn't flood pass one with
false assertion-free findings. Playwright
`.spec` files are out of scope — they're e2e/visual specs, not unit tests, and
auditing them by this yardstick would misjudge them. jest, mocha, ava, and
chai are likewise out of scope. A missing `@babel/parser` prints a `run npm
ci` message and exits: a failed audit. Report it per
`~/.agents/skills/all-audits/SKILL.md` § Pinned tools.
