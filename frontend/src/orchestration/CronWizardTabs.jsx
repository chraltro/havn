import { useState, useEffect, useMemo } from "react";
import { s } from "./styles";
import { afterWhich, parseIntervalSchedule, detectFieldMode, buildField, WEEKDAY_NAMES, MONTH_NAMES, MONTH_SHORT, WEEKDAY_SHORT } from "./cron";

const COMMON_PRESETS = [
  { label: "Every minute",                          cron: "* * * * *" },
  { label: "Every 5 minutes",                       cron: "*/5 * * * *" },
  { label: "Every 15 minutes",                      cron: "*/15 * * * *" },
  { label: "Every 30 minutes",                      cron: "*/30 * * * *" },
  { label: "Every hour (on the hour)",              cron: "0 * * * *" },
  { label: "Every 2 hours",                         cron: "0 */2 * * *" },
  { label: "Every 6 hours",                         cron: "0 */6 * * *" },
  { label: "Every day at midnight",                 cron: "0 0 * * *" },
  { label: "Every day at 06:00",                  cron: "0 6 * * *" },
  { label: "Every weekday at 09:00 (Mon–Fri)",    cron: "0 9 * * 1-5" },
  { label: "Every Monday at 09:00",               cron: "0 9 * * 1" },
  { label: "Every Friday at 17:00",               cron: "0 17 * * 5" },
  { label: "Every Saturday at midnight",            cron: "0 0 * * 6" },
  { label: "1st of every month at midnight",        cron: "0 0 1 * *" },
  { label: "15th of every month at midnight",       cron: "0 0 15 * *" },
  { label: "Last day of month (28th fallback)",     cron: "0 0 28 * *" },
  { label: "1st of January at midnight (yearly)",   cron: "0 0 1 1 *" },
];

/* Common presets tab ------------------------------------------------- */
export function CommonTab({ parts, setParts }) {
  const currentExpr = parts.join(" ");
  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 12, color: "var(--havn-text-dim)", marginBottom: 10 }}>
        Pick a quick preset, then switch to any other tab to fine-tune.
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
        {COMMON_PRESETS.map((p) => {
          const active = currentExpr === p.cron;
          return (
            <button
              aria-pressed={active}
              key={p.cron}
              style={{
                ...s.btn,
                textAlign: "left",
                padding: "8px 10px",
                fontSize: 12,
                background: active ? "color-mix(in srgb, var(--havn-accent) 15%, transparent)" : "var(--havn-btn-bg)",
                border: `1px solid ${active ? "var(--havn-accent)" : "var(--havn-btn-border)"}`,
                color: active ? "var(--havn-accent)" : "var(--havn-text)",
              }}
              onClick={() => setParts(p.cron.split(/\s+/))}
            >
              <div style={{ fontWeight: 500 }}>{p.label}</div>
              <code style={{ fontSize: 10, color: "var(--havn-text-dim)" }}>{p.cron}</code>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/* After another job --------------------------------------------------- */
export function AfterTab({ jobs, afterExpr, setAfterExpr }) {
  const now = afterWhich(afterExpr) || "";
  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 12, color: "var(--havn-text-dim)", marginBottom: 10 }}>
        Start this job when another one has succeeded, whoever started that one. A run that failed starts nothing.
      </div>
      {jobs.length === 0 ? (
        <div style={{ fontSize: 13 }}>There is no other job yet.</div>
      ) : (
        <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
          After
          <select value={now} onChange={(e) => setAfterExpr(e.target.value ? `after ${e.target.value}` : "")} style={{ ...s.input, width: 280 }}>
            <option value="">Choose a job</option>
            {now && !jobs.includes(now) && <option value={now}>{now}</option>}
            {jobs.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
      )}
    </div>
  );
}

/* Interval tab ------------------------------------------------------- */
export function IntervalTab({ intervalExpr, setIntervalExpr }) {
  // Seed from existing interval expression if any
  const parsed = parseIntervalSchedule(intervalExpr);
  const [n, setN] = useState(parsed ? parsed.n : 15);
  const [unit, setUnit] = useState(parsed ? parsed.unit : "minute");

  const apply = () => {
    const num = Math.max(1, parseInt(n, 10) || 1);
    // Minute/hour intervals can be expressed cleanly in cron (when N divides
    // 60 or 24), but for consistency and flexibility across ALL units we
    // always emit the interval form. The scheduler handles both.
    const pluralUnit = num === 1 ? unit : `${unit}s`;
    const expr = `every ${num} ${pluralUnit}`;
    setIntervalExpr(expr);
  };

  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 12, color: "var(--havn-text-dim)", marginBottom: 10 }}>
        Run the job at a regular interval. Unlike cron, interval schedules
        track the last fire time so "every 2 weeks" means literally 14 days
        after the previous run.
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
        <span style={{ fontSize: 13 }}>Every</span>
        <input
          type="number"
          min="1"
          value={n}
          onChange={(e) => setN(e.target.value)}
          style={{ ...s.input, width: 80 }}
        />
        <select
          value={unit}
          onChange={(e) => setUnit(e.target.value)}
          style={{ ...s.input, width: 140 }}
        >
          <option value="minute">minute(s)</option>
          <option value="hour">hour(s)</option>
          <option value="day">day(s)</option>
          <option value="week">week(s)</option>
          <option value="month">month(s) (~30 days)</option>
          <option value="year">year(s) (~365 days)</option>
        </select>
        <button style={s.btnPrimary} onClick={apply}>Apply</button>
      </div>
      <div style={{ fontSize: 11, color: "var(--havn-text-dim)", lineHeight: 1.5, padding: "8px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: 4 }}>
        <strong>Interval presets:</strong>{" "}
        {[
          { label: "every 15 min", n: 15, unit: "minute" },
          { label: "every 30 min", n: 30, unit: "minute" },
          { label: "every 1 hour", n: 1, unit: "hour" },
          { label: "every 6 hours", n: 6, unit: "hour" },
          { label: "every 1 day", n: 1, unit: "day" },
          { label: "every 3 days", n: 3, unit: "day" },
          { label: "every 1 week", n: 1, unit: "week" },
          { label: "every 2 weeks", n: 2, unit: "week" },
          { label: "every 1 month", n: 1, unit: "month" },
        ].map((p, i) => (
          <button
            key={i}
            type="button"
            style={{
              ...s.btn,
              fontSize: 10,
              padding: "2px 8px",
              marginRight: 4,
              marginTop: 4,
            }}
            onClick={() => {
              setN(p.n);
              setUnit(p.unit);
              setIntervalExpr(`every ${p.n} ${p.n === 1 ? p.unit : `${p.unit}s`}`);
            }}
          >
            {p.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/* Generic per-field tab (minutes & hours) ---------------------------- */
export function FieldTab({ idx, label, min, max, parts, setField }) {
  const initial = useMemo(() => detectFieldMode(parts[idx]), [parts, idx]);
  const [mode, setMode] = useState(initial.mode);
  const [everyN, setEveryN] = useState(initial.n || (idx === 0 ? 5 : 1));
  const [specific, setSpecific] = useState(initial.specific || []);
  const [rangeFrom, setRangeFrom] = useState(initial.from ?? min);
  const [rangeTo, setRangeTo] = useState(initial.to ?? max);

  // Inputs keep the raw string while typing (so clearing the field doesn't
  // snap to a default mid-edit) and clamp on blur; the cron field is always
  // built from the clamped value so an empty/invalid input can't emit NaN.
  const clampInt = (value, lo, hi, fallback) => {
    const num = parseInt(value, 10);
    if (Number.isNaN(num)) return fallback;
    return Math.min(hi, Math.max(lo, num));
  };

  useEffect(() => {
    // Rebuild field when any mode control changes
    const next = buildField(
      mode,
      { n: clampInt(everyN, 1, max, 1), specific },
      { from: clampInt(rangeFrom, min, max, min), to: clampInt(rangeTo, min, max, max) },
    );
    setField(idx, next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, everyN, specific, rangeFrom, rangeTo]);

  const toggle = (v) => {
    setSpecific((prev) => (prev.includes(v) ? prev.filter((x) => x !== v) : [...prev, v]));
  };

  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 8 }}>{label}</div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
        {[
          { id: "every",    label: `Every ${label.toLowerCase()}` },
          { id: "every-n",  label: "Every N" },
          { id: "specific", label: "Specific values" },
          { id: "range",    label: "Range (from-to)" },
        ].map((m) => (
          <button
            key={m.id}
            style={{
              ...s.btn,
              ...(mode === m.id && { background: "color-mix(in srgb, var(--havn-accent) 15%, transparent)", border: "1px solid var(--havn-accent)", color: "var(--havn-accent)" }),
            }}
            onClick={() => setMode(m.id)}
          >
            {m.label}
          </button>
        ))}
      </div>

      {mode === "every" && (
        <div style={{ fontSize: 12, color: "var(--havn-text-dim)" }}>
          Fires at every {label.toLowerCase().slice(0, -1)} value ({min}{"\u2013"}{max}).
        </div>
      )}
      {mode === "every-n" && (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span style={{ fontSize: 13 }}>Every</span>
          <input
            type="number"
            min="1"
            max={max}
            value={everyN}
            onChange={(e) => setEveryN(e.target.value)}
            onBlur={() => setEveryN(clampInt(everyN, 1, max, 1))}
            style={{ ...s.input, width: 80 }}
          />
          <span style={{ fontSize: 13, color: "var(--havn-text-dim)" }}>
            {label.toLowerCase()} starting at {label === "Minutes" ? ":00" : "00:00"}
          </span>
        </div>
      )}
      {mode === "specific" && (
        <div>
          <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 6 }}>
            Click to toggle individual values
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(12, 1fr)", gap: 4 }}>
            {Array.from({ length: max - min + 1 }, (_, i) => i + min).map((v) => {
              const active = specific.includes(v);
              return (
                <button
                  aria-pressed={active}
                  key={v}
                  type="button"
                  style={{
                    padding: "4px 0",
                    background: active ? "var(--havn-accent)" : "var(--havn-bg-tertiary)",
                    color: active ? "var(--havn-on-accent)" : "var(--havn-text)",
                    border: "1px solid var(--havn-border-light)",
                    borderRadius: 4,
                    cursor: "pointer",
                    fontSize: 11,
                  }}
                  onClick={() => toggle(v)}
                >
                  {v}
                </button>
              );
            })}
          </div>
        </div>
      )}
      {mode === "range" && (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span style={{ fontSize: 13 }}>From</span>
          <input
            type="number" min={min} max={max}
            value={rangeFrom}
            onChange={(e) => setRangeFrom(e.target.value)}
            onBlur={() => setRangeFrom(clampInt(rangeFrom, min, max, min))}
            style={{ ...s.input, width: 70 }}
          />
          <span style={{ fontSize: 13 }}>to</span>
          <input
            type="number" min={min} max={max}
            value={rangeTo}
            onChange={(e) => setRangeTo(e.target.value)}
            onBlur={() => setRangeTo(clampInt(rangeTo, min, max, max))}
            style={{ ...s.input, width: 70 }}
          />
        </div>
      )}
    </div>
  );
}

/* Day of month tab with nth-weekday helper --------------------------- */
export function DomTab({ parts, setParts }) {
  const [mode, setMode] = useState("every");
  const [nth, setNth] = useState(2);
  const [nthDow, setNthDow] = useState(5); // Friday
  const [specific, setSpecific] = useState([1]);

  const apply = (newMode) => {
    setMode(newMode);
    const next = [...parts];
    if (newMode === "every") {
      next[2] = "*";
      setParts(next);
    } else if (newMode === "first") {
      next[2] = "1";
      setParts(next);
    } else if (newMode === "last") {
      // Closest standard approximation: 28th. Comment documents the caveat.
      next[2] = "28";
      setParts(next);
    }
  };

  const applySpecific = () => {
    const next = [...parts];
    next[2] = specific.length > 0 ? specific.sort((a, b) => a - b).join(",") : "*";
    setParts(next);
  };

  const applyNth = () => {
    // Nth weekday of month = day-of-month range for exactly one week, combined
    // with a specific day-of-week. Week 1 = days 1-7, week 2 = 8-14, etc.
    const weekStart = (nth - 1) * 7 + 1;
    const weekEnd = weekStart + 6;
    const next = [...parts];
    next[2] = `${weekStart}-${weekEnd}`;
    next[4] = String(nthDow);
    setParts(next);
  };

  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 8 }}>Day of Month</div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
        {[
          { id: "every",    label: "Every day" },
          { id: "specific", label: "Specific days" },
          { id: "first",    label: "1st of month" },
          { id: "last",     label: "Last day (28th)" },
          { id: "nth",      label: "Nth weekday of month" },
        ].map((m) => (
          <button
            key={m.id}
            style={{
              ...s.btn,
              ...(mode === m.id && { background: "color-mix(in srgb, var(--havn-accent) 15%, transparent)", border: "1px solid var(--havn-accent)", color: "var(--havn-accent)" }),
            }}
            onClick={() => apply(m.id)}
          >
            {m.label}
          </button>
        ))}
      </div>
      {mode === "specific" && (
        <div>
          <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 6 }}>
            Pick specific dates, then click Apply.
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(10, 1fr)", gap: 4, marginBottom: 8 }}>
            {Array.from({ length: 31 }, (_, i) => i + 1).map((v) => {
              const active = specific.includes(v);
              return (
                <button
                  aria-pressed={active}
                  key={v}
                  type="button"
                  style={{
                    padding: "4px 0",
                    background: active ? "var(--havn-accent)" : "var(--havn-bg-tertiary)",
                    color: active ? "var(--havn-on-accent)" : "var(--havn-text)",
                    border: "1px solid var(--havn-border-light)",
                    borderRadius: 4,
                    cursor: "pointer",
                    fontSize: 11,
                  }}
                  onClick={() => {
                    setSpecific((prev) => prev.includes(v) ? prev.filter((x) => x !== v) : [...prev, v]);
                  }}
                >
                  {v}
                </button>
              );
            })}
          </div>
          <button style={s.btnPrimary} onClick={applySpecific}>Apply</button>
        </div>
      )}
      {mode === "nth" && (
        <div>
          <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 8 }}>
            Standard 5-field cron doesn't have a native "nth weekday" token. This
            uses the day-range trick: day 1-7 is the 1st week, 8-14 the 2nd, etc.
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ fontSize: 13 }}>The</span>
            <select value={nth} onChange={(e) => setNth(parseInt(e.target.value, 10))} style={{ ...s.input, width: 90 }}>
              <option value={1}>1st</option>
              <option value={2}>2nd</option>
              <option value={3}>3rd</option>
              <option value={4}>4th</option>
            </select>
            <select value={nthDow} onChange={(e) => setNthDow(parseInt(e.target.value, 10))} style={{ ...s.input, width: 120 }}>
              {WEEKDAY_NAMES.map((name, i) => <option key={i} value={i}>{name}</option>)}
            </select>
            <span style={{ fontSize: 13, color: "var(--havn-text-dim)" }}>of the month</span>
            <button style={s.btnPrimary} onClick={applyNth}>Apply</button>
          </div>
          <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginTop: 8 }}>
            Tip: to schedule "every 2nd Friday of March", apply this and then go to
            the Month tab to restrict to March only.
          </div>
        </div>
      )}
    </div>
  );
}

/* Month tab ---------------------------------------------------------- */
export function MonthTab({ parts, setField }) {
  const current = parts[3];
  const isAll = current === "*";
  const selected = isAll ? [] : current.split(",").map((x) => parseInt(x, 10)).filter((n) => !isNaN(n));

  const toggle = (m) => {
    const set = new Set(selected);
    if (set.has(m)) set.delete(m);
    else set.add(m);
    if (set.size === 0 || set.size === 12) {
      setField(3, "*");
    } else {
      setField(3, [...set].sort((a, b) => a - b).join(","));
    }
  };

  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 8 }}>Month</div>
      <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 8 }}>
        Click months to restrict. Leaving none selected means every month.
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(6, 1fr)", gap: 6 }}>
        {MONTH_NAMES.map((_, i) => {
          const m = i + 1;
          const active = selected.includes(m);
          return (
            <button
              aria-pressed={active}
              key={m}
              type="button"
              style={{
                padding: "8px 0",
                background: active ? "var(--havn-accent)" : "var(--havn-bg-tertiary)",
                color: active ? "var(--havn-on-accent)" : "var(--havn-text)",
                border: "1px solid var(--havn-border-light)",
                borderRadius: 4,
                cursor: "pointer",
                fontSize: 12,
              }}
              onClick={() => toggle(m)}
            >
              {MONTH_SHORT[i]}
            </button>
          );
        })}
      </div>
      <div style={{ marginTop: 10 }}>
        <button style={s.btn} onClick={() => setField(3, "*")}>Every month</button>
      </div>
    </div>
  );
}

/* Day of week tab ---------------------------------------------------- */
export function DowTab({ parts, setField }) {
  const current = parts[4];
  const selected = current === "*"
    ? []
    : current === "1-5"
      ? [1, 2, 3, 4, 5]
      : current === "0,6" || current === "6,0"
        ? [0, 6]
        : current.split(",").map((x) => parseInt(x, 10)).filter((n) => !isNaN(n));

  const toggle = (d) => {
    const set = new Set(selected);
    if (set.has(d)) set.delete(d);
    else set.add(d);
    if (set.size === 0 || set.size === 7) {
      setField(4, "*");
    } else if ([...set].sort().join(",") === "1,2,3,4,5") {
      setField(4, "1-5");
    } else {
      setField(4, [...set].sort((a, b) => a - b).join(","));
    }
  };

  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 8 }}>Day of Week</div>
      <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 8 }}>
        POSIX cron weekdays: <strong>0 = Sunday</strong>, 1 = Monday, ..., 6 = Saturday.
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: 6, marginBottom: 10 }}>
        {WEEKDAY_NAMES.map((_, i) => {
          const active = selected.includes(i);
          return (
            <button
              aria-pressed={active}
              key={i}
              type="button"
              style={{
                padding: "10px 0",
                background: active ? "var(--havn-accent)" : "var(--havn-bg-tertiary)",
                color: active ? "var(--havn-on-accent)" : "var(--havn-text)",
                border: "1px solid var(--havn-border-light)",
                borderRadius: 4,
                cursor: "pointer",
                fontSize: 12,
              }}
              onClick={() => toggle(i)}
            >
              <div style={{ fontWeight: 600 }}>{WEEKDAY_SHORT[i]}</div>
              <div style={{ fontSize: 9, opacity: 0.7 }}>{i}</div>
            </button>
          );
        })}
      </div>
      <div style={{ display: "flex", gap: 6 }}>
        <button style={s.btn} onClick={() => setField(4, "*")}>Every day</button>
        <button style={s.btn} onClick={() => setField(4, "1-5")}>Weekdays only</button>
        <button style={s.btn} onClick={() => setField(4, "0,6")}>Weekends only</button>
      </div>
    </div>
  );
}

/* Advanced raw cron tab ---------------------------------------------- */
export function AdvancedTab({ parts, setParts }) {
  const [raw, setRaw] = useState(parts.join(" "));
  useEffect(() => { setRaw(parts.join(" ")); }, [parts]);

  const apply = () => {
    const next = raw.trim().split(/\s+/);
    if (next.length === 5) setParts(next);
  };

  return (
    <div style={{ padding: "12px 4px" }}>
      <div style={{ fontSize: 13, fontWeight: 500, marginBottom: 8 }}>Raw cron expression</div>
      <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 8 }}>
        Format: <code style={s.codeSm}>minute hour day-of-month month day-of-week</code>.
        Supports <code style={s.codeSm}>*</code>, <code style={s.codeSm}>*/N</code>,
        <code style={s.codeSm}> N-M</code>, <code style={s.codeSm}>a,b,c</code>.
      </div>
      <div style={{ display: "flex", gap: 6 }}>
        <input
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          style={{ ...s.input, flex: 1, fontFamily: "var(--havn-font-mono)" }}
          placeholder="0 6 * * *"
        />
        <button style={s.btnPrimary} onClick={apply}>Apply</button>
      </div>
    </div>
  );
}
