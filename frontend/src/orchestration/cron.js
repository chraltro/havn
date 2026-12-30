import { $f, $locale, $t } from "../words";

/* ------------------------------------------------------------------ */
/* Cron engine (client-side matching + description + next runs)        */
/* ------------------------------------------------------------------ */

// POSIX cron weekday: 0=Sun, 1=Mon, ..., 6=Sat.
const called = (n, day, as) => Array.from({ length: n }, (_, i) => day(i).toLocaleDateString($locale() === "nb" ? "nb-NO" : "en-US", { ...as, timeZone: "UTC" }));
const weekdays = (weekday) => called(7, (i) => new Date(Date.UTC(2023, 0, 1 + i)), { weekday });
const months = (month) => called(12, (i) => new Date(Date.UTC(2023, i, 1)), { month });
export const WEEKDAY_NAMES = weekdays("long");
export const WEEKDAY_SHORT = weekdays("short");
export const MONTH_NAMES = months("long");
export const MONTH_SHORT = months("short");

function ordinal(n) {
  if ($locale() === "nb") return `${n}.`;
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

/** The job an "after <job>" schedule waits for, or null. */
export function afterWhich(expr) {
  return /^\s*after\s+(?:job\s+)?(\S.*?)\s*$/i.exec(expr || "")?.[1] ?? null;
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
  if (afterWhich(expr)) return true;
  if (isIntervalSchedule(expr)) return parseIntervalSchedule(expr) != null;
  return parseCron(expr) != null;
}

// Next N runs for a schedule expression. Works for both cron and interval.
export function nextRunsForSchedule(expr, count = 5, lastFireIso = null) {
  if (afterWhich(expr)) return [];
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

const names = (list, from) => Object.fromEntries(list.map((n, i) => [n, i + from]));

// The fields as the server reads them (engine/cron.py): lowest, highest, and the names a value can have.
const FIELDS = [
  ["minute", 0, 59, {}],
  ["hour", 0, 23, {}],
  ["day of month", 1, 31, {}],
  ["month", 1, 12, names("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(" "), 1)],
  ["day of week", 0, 7, names("SUN MON TUE WED THU FRI SAT".split(" "), 0)],
];
const ALIASES = {
  "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *", "@weekly": "0 0 * * 0",
  "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@hourly": "0 * * * *",
};

function valueOf(text, [field, low, high, known]) {
  if (text.toUpperCase() in known) return known[text.toUpperCase()];
  if (!/^\d+$/.test(text)) throw new Error(`${field}: "${text}" is not a number`);
  const value = parseInt(text, 10);
  if (value < low || value > high) throw new Error(`${field}: ${value} is outside ${low}-${high}`);
  return value;
}

// The values one field allows. Throws what is wrong with it.
function fieldAllowed(text, spec) {
  const [field, low, high] = spec;
  const set = new Set();
  for (const part of text.split(",")) {
    if (!part) throw new Error(`${field}: something is missing in "${text}"`);
    const [head, step, ...more] = part.split("/");
    if (more.length || (step !== undefined && !(/^\d+$/.test(step) && parseInt(step, 10) > 0))) {
      throw new Error(`${field}: "${part}" has no whole number after the /`);
    }
    let lo = low;
    let hi = high;
    if (head.includes("-")) {
      const at = head.indexOf("-");
      lo = valueOf(head.slice(0, at), spec);
      hi = valueOf(head.slice(at + 1), spec);
      if (lo > hi) throw new Error(`${field}: ${head} goes backwards`);
    } else if (head !== "*") {
      lo = valueOf(head, spec);
      if (step === undefined) hi = lo;
    }
    for (let v = lo; v <= hi; v += parseInt(step ?? "1", 10)) set.add(v);
  }
  return set;
}

function readCron(expr) {
  const parts = (ALIASES[expr.trim().toLowerCase()] ?? expr.trim()).split(/\s+/);
  if (parts.length !== 5) {
    throw new Error(`A schedule has 5 fields (minute, hour, day of month, month, day of week), and this has ${parts.length}. "every 30 minutes" and "after <job>" can also be used.`);
  }
  const [min, hour, dom, mon, dow] = parts.map((part, i) => fieldAllowed(part, FIELDS[i]));
  if (dow.delete(7)) dow.add(0);
  return { min, hour, dom, mon, dow, parts };
}

export function parseCron(expr) {
  if (!expr || !expr.trim()) return null;
  try {
    return readCron(expr);
  } catch {
    return null;
  }
}

/** What is wrong with a schedule, naming the field, or null. */
export function scheduleProblem(expr) {
  if (!expr?.trim()) return "The schedule is empty";
  if (isValidSchedule(expr)) return null;
  if (/^\s*every\b/i.test(expr)) return 'Write it as "every 30 minutes", with a whole number and minutes, hours, days, weeks, months or years';
  try {
    readCron(expr);
    return null;
  } catch (e) {
    return e.message[0].toUpperCase() + e.message.slice(1);
  }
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
  // As the server: a field that starts with * is not a restriction.
  const domRestricted = !domPart.startsWith("*");
  const dowRestricted = !dowPart.startsWith("*");
  return domRestricted && dowRestricted ? domMatch || dowMatch : domMatch && dowMatch;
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
  if (!expr || !expr.trim()) return "No schedule, runs on demand only";
  if (afterWhich(expr)) return `When ${afterWhich(expr)} has succeeded`;
  // Interval schedules route to their own describer
  if (isIntervalSchedule(expr)) {
    const desc = describeInterval(expr);
    return desc || "Invalid interval expression";
  }
  const parts = parseCron(expr)?.parts;
  if (!parts) return scheduleProblem(expr);

  const [m, h, dom, mon, dow] = parts;

  const minAsInt = /^\d+$/.test(m) ? parseInt(m, 10) : null;
  const hourAsInt = /^\d+$/.test(h) ? parseInt(h, 10) : null;

  const timeStr = () => {
    if (minAsInt == null || hourAsInt == null) return null;
    return `${String(hourAsInt).padStart(2, "0")}:${String(minAsInt).padStart(2, "0")}`;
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
    const dows = [...parseCron(expr).dow].sort((x, y) => (x || 7) - (y || 7));
    const which = { "1,2,3,4,5": $t("weekday"), "6,0": $t("weekend"), "1,2,3,4,5,6,0": $t("day") }[dows.join(",")]
      ?? (dows.length === 1 ? WEEKDAY_NAMES[dows[0]] : dows.map((d) => WEEKDAY_SHORT[d]).join(", "));
    return t ? `Every ${which} at ${t}` : `Every ${which}`;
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
      const ord = [$t("first"), $t("second"), $t("third"), $t("fourth")][weekNum - 1] || `${weekNum}th`;
      return t
        ? `On the ${ord} ${dayName} of ${monPhrase} at ${t}`
        : `On the ${ord} ${dayName} of ${monPhrase}`;
    }
  }

  // Fallback: spelled-out field-by-field
  const fieldDesc = (field, unit, names) => {
    if (field === "*") return $f("every {0}", [unit]);
    if (/^\*\/\d+$/.test(field)) return $f("every {0} {1}s", [field.slice(2), unit]);
    if (/^\d+$/.test(field)) {
      const n = parseInt(field, 10);
      return names ? names[n] || String(n) : String(n);
    }
    return field;
  };
  const minDesc = fieldDesc(m, $t("minute"));
  const hourDesc = fieldDesc(h, $t("hour"));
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
