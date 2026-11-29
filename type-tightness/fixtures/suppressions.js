/* eslint-disable */
// eslint-disable-next-line no-console
console.log(1);
// eslint-disable-next-line no-console -- the CLI prints its result
console.log(2);
// @ts-ignore
const a = f();
// @ts-expect-error the stub lacks this overload
const b = g();
const c = h(); // @ts-ignore
// why: slow on CI
it.skip("slow", () => {});
it.skip("slower", () => {});
