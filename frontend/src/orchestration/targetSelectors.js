// Selector helpers. Each target string is a dbt-style selector:
//   schema.name   — just this
//   +schema.name  — this + upstream
//   schema.name+  — this + downstream
//   +schema.name+ — all of the above
export function parseSelector(t) {
  if (!t) return { up: false, down: false, inner: "" };
  let up = false, down = false, inner = t;
  if (inner.startsWith("+")) { up = true; inner = inner.slice(1); }
  if (inner.endsWith("+")) { down = true; inner = inner.slice(0, -1); }
  return { up, down, inner };
}
export function buildSelector(inner, up, down) {
  return `${up ? "+" : ""}${inner}${down ? "+" : ""}`;
}
