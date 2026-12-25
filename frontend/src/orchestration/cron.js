/* ------------------------------------------------------------------ */
/* Cron engine (client-side matching + description + next runs)        */
/* ------------------------------------------------------------------ */

// POSIX cron weekday: 0=Sun, 1=Mon, ..., 6=Sat.
export const WEEKDAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export const WEEKDAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
export const MONTH_NAMES = ["January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December"];
export const MONTH_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function ordinal(n) {
  const suf = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return n + (suf[(v - 20) % 10] || suf[v] || suf[0]);
}

// Interval schedules ("every 2 weeks", "every 30 minutes", etc.) — an
// alternative to cron that expresses elapsed-time intervals. Standard
// 5-field cron can't express "every 2 weeks" or "every 3 days from now"
// because it's stateless, so the backend scheduler tracks last-fire per
// interval schedule and triggers on elapsed time.
const INTERVAL_RE = /^\s*every\s+(\d+)\s+(minute|hour|day|week|month|year)s?\s*$/i;

export function isIntervalSchedule(expr) {
  return INTERVAL_RE.test(expr || "");
}

export function parseIntervalSchedule(expr) {
  const m = INTERVAL_RE.exec(expr || "");
  if (!m) return null;
  const n = parseInt(m[1], 10);
  if (!isFinite(n) || n <= 0) return null;
  const unit = m[2].toLowerCase();
  const UNIT_SEC = {
    minute: 60, hour: 3600, day: 86400,
    week: 86400 * 7, month: 86400 * 30, year: 86400 * 365,
  };
  return { n, unit, seconds: n * UNIT_SEC[unit] };
}

function describeInterval(expr) {
  const p = parseIntervalSchedule(expr);
  if (!p) return null;
  return `Every ${p.n} ${p.unit}${p.n === 1 ? "" : "s"}`;
}

// A schedule expression is valid if it's either a real cron OR an interval.
export function isValidSchedule(expr) {
  if (!expr || !expr.trim()) return false;
  if (isIntervalSchedule(expr)) return parseIntervalSchedule(expr) != null;
  return parseCron(expr) != null;
}

// Next N runs for a schedule expression. Works for both cron and interval.
export function nextRunsForSchedule(expr, count = 5, lastFireIso = null) {
  if (isIntervalSchedule(expr)) {
    const p = parseIntervalSchedule(expr);
    if (!p) return [];
    const base = lastFireIso ? new Date(lastFireIso) : new Date();
    if (isNaN(base.getTime())) return [];
    const out = [];
    for (let i = 1; i <= count; i++) {
      out.push(new Date(base.getTime() + p.seconds * 1000 * i));
    }
    return out;
  }
  return nextRuns(expr, count);
}

// Parse a single cron field into a set of allowed numeric values.
// Returns Set<number> or null if invalid.
function fieldAllowed(field, minVal, maxVal) {
  if (field === "*" || field === "?") {
    const s = new Set();
    for (let i = minVal; i <= maxVal; i++) s.add(i);
    return s;
  }
  const set = new Set();
  const parts = String(field).split(",");
  for (const part of parts) {
    if (!part) return null;
    let base = part;
    let step = 1;
    if (base.includes("/")) {
      const [b, st] = base.split("/");
      base = b;
      step = parseInt(st, 10);
      if (!isFinite(step) || step <= 0) return null;
    }
    let lo, hi;
    if (base === "*") {
      lo = minVal; hi = maxVal;
    } else if (base.includes("-")) {
      const [l, h] = base.split("-");
      lo = parseInt(l, 10);
      hi = parseInt(h, 10);
    } else {
      lo = parseInt(base, 10);
      hi = lo;
    }
    if (!isFinite(lo) || !isFinite(hi)) return null;
    if (lo < minVal || hi > maxVal || lo > hi) return null;
    for (let v = lo; v <= hi; v += step) set.add(v);
  }
  return set;
}

export function parseCron(expr) {
  if (!expr || !expr.trim()) return null;
  const parts = expr.trim().split(/\s+/);
  if (parts.length !== 5) return null;
  const min = fieldAllowed(parts[0], 0, 59);
  const hour = fieldAllowed(parts[1], 0, 23);
  const dom = fieldAllowed(parts[2], 1, 31);
  const mon = fieldAllowed(parts[3], 1, 12);
  const dow = fieldAllowed(parts[4], 0, 6);
  if (!min || !hour || !dom || !mon || !dow) return null;
  return { min, hour, dom, mon, dow, parts };
}

function matchesCron(parsed, date) {
  if (!parsed) return false;
  // POSIX weekday: 0=Sun..6=Sat. JS getDay() is also 0=Sun..6=Sat.
  if (!parsed.min.has(date.getMinutes())) return false;
  if (!parsed.hour.has(date.getHours())) return false;
  if (!parsed.mon.has(date.getMonth() + 1)) return false;
  // Cron day-of-month and day-of-week: when BOTH are restricted (not `*`),
  // the match is OR (either satisfies). When one is `*`, it's AND with the other.
  const domPart = parsed.parts[2];
  const dowPart = parsed.parts[4];
  const domMatch = parsed.dom.has(date.getDate());
  const dowMatch = parsed.dow.has(date.getDay());
  const domRestricted = domPart !== "*" && domPart !== "?";
  const dowRestricted = dowPart !== "*" && dowPart !== "?";
  if (domRestricted && dowRestricted) {
    if (!domMatch && !dowMatch) return false;
  } else {
    if (domRestricted && !domMatch) return false;
    if (dowRestricted && !dowMatch) return false;
  }
  return true;
}

function nextRuns(expr, count = 5, maxMinutes = 60 * 24 * 400) {
  const parsed = parseCron(expr);
  if (!parsed) return [];
  const results = [];
  const candidate = new Date();
  candidate.setSeconds(0, 0);
  candidate.setMinutes(candidate.getMinutes() + 1);
  for (let i = 0; i < maxMinutes && results.length < count; i++) {
    if (matchesCron(parsed, candidate)) {
      results.push(new Date(candidate.getTime()));
    }
    candidate.setMinutes(candidate.getMinutes() + 1);
  }
  return results;
}

// Human-readable description of a cron or interval expression. Handles
// common cases; falls back to the raw expression for anything it can't
// summarize.
export function describeCron(expr) {
  if (!expr || !expr.trim()) return "No schedule \u2014 on-demand only";
  // Interval schedules route to their own describer
  if (isIntervalSchedule(expr)) {
    const desc = describeInterval(expr);
    return desc || "Invalid interval expression";
  }
  const parts = expr.trim().split(/\s+/);
  if (parts.length !== 5) return "Invalid schedule (expected cron 5-field or 'every N unit')";
  if (!parseCron(expr)) return "Invalid cron expression";

  const [m, h, dom, mon, dow] = parts;

  const minAsInt = /^\d+$/.test(m) ? parseInt(m, 10) : null;
  const hourAsInt = /^\d+$/.test(h) ? parseInt(h, 10) : null;

  const timeStr = () => {
    if (minAsInt == null || hourAsInt == null) return null;
    const ampm = hourAsInt < 12 ? "AM" : "PM";
    const h12 = hourAsInt === 0 ? 12 : hourAsInt > 12 ? hourAsInt - 12 : hourAsInt;
    return `${h12}:${String(minAsInt).padStart(2, "0")} ${ampm}`;
  };

  const everyN = (field) => {
    const match = /^\*\/(\d+)$/.exec(field);
    return match ? parseInt(match[1], 10) : null;
  };

  // Pure interval cases
  if (dom === "*" && mon === "*" && dow === "*") {
    // Every N minutes
    const stepMin = everyN(m);
    if (stepMin && h === "*") return `Every ${stepMin} minute${stepMin === 1 ? "" : "s"}`;
    // Every minute
    if (m === "*" && h === "*") return "Every minute";
    // Every hour on the hour (minute=0)
    if (m === "0" && h === "*") return "Every hour";
    // Every N hours at minute M
    const stepH = everyN(h);
    if (stepH && minAsInt != null) {
      return `Every ${stepH} hour${stepH === 1 ? "" : "s"} at minute ${minAsInt}`;
    }
    // Specific time every day
    if (minAsInt != null && hourAsInt != null) {
      return `Every day at ${timeStr()}`;
    }
  }

  // Weekday patterns
  if (dom === "*" && mon === "*" && dow !== "*") {
    const t = timeStr();
    const dows = dow.split(",").map((x) => parseInt(x, 10)).filter((n) => !isNaN(n));
    if (dow === "1-5") return t ? `Every weekday at ${t}` : `Every weekday`;
    if (dow === "0,6" || dow === "6,0") return t ? `Every weekend at ${t}` : `Every weekend`;
    if (dows.length === 1) {
      return t
        ? `Every ${WEEKDAY_NAMES[dows[0]]} at ${t}`
        : `Every ${WEEKDAY_NAMES[dows[0]]}`;
    }
    if (dows.length > 1) {
      const list = dows.map((d) => WEEKDAY_SHORT[d]).join(", ");
      return t ? `Every ${list} at ${t}` : `Every ${list}`;
    }
  }

  // Specific day-of-month
  if (dom !== "*" && dow === "*") {
    const t = timeStr();
    if (/^\d+$/.test(dom)) {
      const dayNum = parseInt(dom, 10);
      if (mon === "*") {
        return t
          ? `On the ${ordinal(dayNum)} of every month at ${t}`
          : `On the ${ordinal(dayNum)} of every month`;
      }
      if (/^\d+$/.test(mon)) {
        return t
          ? `On ${MONTH_NAMES[parseInt(mon, 10) - 1]} ${ordinal(dayNum)} at ${t}`
          : `On ${MONTH_NAMES[parseInt(mon, 10) - 1]} ${ordinal(dayNum)}`;
      }
    }
  }

  // Nth-weekday-of-month trick: dom is a 7-day range + specific dow
  if (/^\d+-\d+$/.test(dom) && /^\d+$/.test(dow)) {
    const [lo, hi] = dom.split("-").map((x) => parseInt(x, 10));
    if (hi - lo === 6) {
      const weekNum = Math.ceil(lo / 7); // 1=1st week, 2=2nd, etc.
      const dayName = WEEKDAY_NAMES[parseInt(dow, 10)];
      const t = timeStr();
      const monPhrase = mon === "*" ? "every month" : /^\d+$/.test(mon) ? MONTH_NAMES[parseInt(mon, 10) - 1] : `month(s) ${mon}`;
      const ord = ["first", "second", "third", "fourth"][weekNum - 1] || `${weekNum}th`;
      return t
        ? `On the ${ord} ${dayName} of ${monPhrase} at ${t}`
        : `On the ${ord} ${dayName} of ${monPhrase}`;
    }
  }

  // Fallback: spelled-out field-by-field
  const fieldDesc = (field, unit, names) => {
    if (field === "*") return `every ${unit}`;
    if (/^\*\/\d+$/.test(field)) return `every ${field.slice(2)} ${unit}s`;
    if (/^\d+$/.test(field)) {
      const n = parseInt(field, 10);
      return names ? names[n] || String(n) : String(n);
    }
    return field;
  };
  const minDesc = fieldDesc(m, "minute");
  const hourDesc = fieldDesc(h, "hour");
  return `Runs at ${minDesc} of ${hourDesc}, day ${dom}, month ${mon}, weekday ${dow}`;
}

// Build a cron field string from a mode + values (used by the wizard).
export function buildField(mode, values, range) {
  if (mode === "every") return "*";
  if (mode === "every-n") {
    const n = parseInt(values?.n, 10);
    return isFinite(n) && n > 0 ? `*/${n}` : "*";
  }
  if (mode === "specific") {
    const list = (values?.specific || []).filter((v) => v !== "" && v != null);
    if (list.length === 0) return "*";
    return list.sort((a, b) => Number(a) - Number(b)).join(",");
  }
  if (mode === "range") {
    if (range?.from == null || range?.to == null) return "*";
    return `${range.from}-${range.to}`;
  }
  if (mode === "raw") return values?.raw || "*";
  return "*";
}

// Detect which mode a raw cron field is in (for initial load from existing cron).
export function detectFieldMode(field) {
  if (!field || field === "*") return { mode: "every" };
  if (/^\*\/\d+$/.test(field)) return { mode: "every-n", n: parseInt(field.slice(2), 10) };
  if (/^\d+-\d+$/.test(field)) {
    const [from, to] = field.split("-").map((x) => parseInt(x, 10));
    return { mode: "range", from, to };
  }
  if (/^(\d+)(,\d+)*$/.test(field)) {
    return { mode: "specific", specific: field.split(",").map((x) => parseInt(x, 10)) };
  }
  return { mode: "raw", raw: field };
}
