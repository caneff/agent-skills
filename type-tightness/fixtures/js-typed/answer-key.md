# Answer key — JavaScript

`tsc -p <throwaway config>` run in `type-tightness/fixtures/js-typed/` (tsc 7.0.2,
pinned by the root `package-lock.json`; check-JS, `noImplicitAny`, no emit)
reports, captured:

```
typed.js(17,25): error TS7006: Parameter 'a' implicitly has an 'any' type.
typed.js(17,28): error TS7006: Parameter 'b' implicitly has an 'any' type.
typed.js(21,23): error TS7006: Parameter 'x' implicitly has an 'any' type.
typed.js(23,26): error TS7006: Parameter 'z' implicitly has an 'any' type.
typed.js(27,19): error TS7006: Parameter 'q' implicitly has an 'any' type.
```

| File:line | Row | Why |
|---|---|---|
| typed.js:1, 8, 13 | `explicit-any` | JSDoc `@param {any}`, `@returns {any}`, `@type {any}`: the compiler accepts these, so the JSDoc scan finds them |
| typed.js:17 (`a`, `b`) | `implicit-any` | exported function, no JSDoc |
| typed.js:21 (`x`) | `implicit-any` | exported arrow function |
| typed.js:23 (`z`) | `implicit-any` | `export default function` |
| typed.js:27 (`q`) | none | the compiler reports it, but `internal` is not exported |

`@ts-ignore` and `@ts-expect-error` with no reason are the suppression pass's
(`fixtures/suppressions.js`), so this pass does not repeat them.

`js-untyped/` holds two exported functions (three parameters) and no JSDoc type
at all: the compiler reports all three, and the audit returns one `no-jsdoc-types`
summary row in their place.
