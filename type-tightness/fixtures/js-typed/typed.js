/** @param {any} raw */
export function parse(raw) {
  return JSON.parse(raw);
}

/**
 * @param {string} name
 * @returns {any}
 */
export function load(name) {
  return name;
}

/** @type {any} */
export const cache = {};

export function untyped(a, b) {
  return a + b;
}

export const arrow = (x) => x;

export default function (z) {
  return z;
}

function internal(q) {
  return q;
}

/** @param {number} n */
export function tight(n) {
  return internal(n);
}
