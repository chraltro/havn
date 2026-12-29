/**
 * How well a name answers what somebody typed, lower is better, -1 for not at all.
 *
 * What is typed in full comes first, then what a name begins with, then what
 * it contains, and letters spread over the name last.
 */
export function rankName(query, name) {
  const q = query.trim().toLowerCase();
  const t = String(name || "").toLowerCase();
  if (!q || !t) return -1;
  // "hr_employee", "hr_employee.sql" and "bronze.hr_employee" all name the
  // whole of transform/bronze/hr_employee.sql.
  const file = t.split("/").pop();
  const bare = file.replace(/\.(sql|py|yml|yaml|csv|dpnb|md)$/, "");
  const last = bare.split(".").pop();
  if ([t, file, bare, last].includes(q)) return 0;
  const more = (t.length - q.length) / 1000;
  if ([t, file, last].some((n) => n.startsWith(q))) return 1 + more;
  if (t.includes(q)) return 10 + more;
  const spread = lettersInOrder(q, t);
  return spread < 0 ? -1 : 100 + spread;
}

/** The letters skipped to find those of `q` in order in `t`, or -1. */
function lettersInOrder(q, t) {
  let at = 0;
  let skipped = 0;
  for (const c of q) {
    const i = t.indexOf(c, at);
    if (i < 0) return -1;
    skipped += i - at;
    at = i + 1;
  }
  return skipped;
}
