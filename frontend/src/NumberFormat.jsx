import React, { useState } from "react";
import { dateWriter } from "./charts/columns";
import { formatNumber, isPattern } from "./charts/style";
import { useLanguage } from "./simple/language";
import ColorField from "./looks/ColorField";
import { useTr } from "./widgetEditorCopy";

/*
 * How numbers and dates are written, chosen the same way for a chart, a key
 * figure and a column of a table.
 */

const READY = [["plain", "Plain"], ["compact", "Compact (K/M/B)"], ["percent", "Percentage"], ["currency", "Currency"]];
const UNITS = [["thousands", "Thousands"], ["millions", "Millions"], ["billions", "Billions"]];
const FIRST_PATTERN = "#,##0.0";

/** `value` is { format, decimals, units, currency }; `onChange` gets what changed. `currency` draws the field for the currency. */
export function NumberFormat({ value, onChange, most = 6, currency, st }) {
  const tr = useTr();
  const { format, decimals, units } = value;
  const own = isPattern(format);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div style={{ display: "flex", gap: 8 }}>
        <select
          aria-label={tr("Number format")}
          style={{ ...st.select, flex: 2, minWidth: 0 }}
          value={own ? "own" : format || "auto"}
          onChange={(e) => onChange({ format: e.target.value === "auto" ? undefined : e.target.value === "own" ? FIRST_PATTERN : e.target.value })}
        >
          <option value="auto">{tr("Auto")}</option>
          {READY.map(([id, name]) => <option key={id} value={id}>{tr(name)}</option>)}
          <option value="own">{tr("A pattern of your own")}</option>
        </select>
        {format === "currency" && currency}
        {!own && (
          <input
            type="number"
            aria-label={tr("Decimals")}
            min={0}
            max={most}
            style={{ ...st.input, width: 64, minWidth: 0, flex: 1 }}
            value={decimals ?? ""}
            placeholder={tr("Decimals")}
            onChange={(e) => onChange({ decimals: e.target.value === "" ? undefined : Number(e.target.value) })}
          />
        )}
      </div>
      {own && (
        <Pattern st={st} value={format} onChange={(to) => onChange({ format: to })} />
      )}
      {!own && format !== "percent" && format !== "compact" && (
        <label>
          <span style={st.fieldLabel}>{tr("Shown in")}</span>
          <select aria-label={tr("Shown in")} style={st.select} value={units || ""} onChange={(e) => onChange({ units: e.target.value || undefined })}>
            <option value="">{tr("The numbers as they are")}</option>
            {UNITS.map(([id, name]) => <option key={id} value={id}>{tr(name)}</option>)}
          </select>
        </label>
      )}
    </div>
  );
}

/** A pattern for numbers, with what it makes of one. */
export function Pattern({ value, onChange, st }) {
  const tr = useTr();
  const locale = useLanguage(undefined);
  return (
    <label>
      <span style={st.fieldLabel}>{tr("Pattern")}</span>
      <Typed style={st.input} label={tr("Pattern")} value={value} right={isPattern} onChange={onChange} />
      <span style={{ display: "block", fontSize: 11, marginTop: 4, color: "var(--havn-text-secondary)" }}>
        {tr("1234567.891 is written {number}. As in a spreadsheet: # and 0 are digits, a comma at the end divides by a thousand, and % is a share.", { number: formatNumber(1234567.891, value, null, null, locale) })}
      </span>
    </label>
  );
}

const DATES = ["DD.MM.YYYY", "YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "MMM DD", "MMM YYYY", "MMMM YYYY", "MMM", "MMMM", "YYYY", "Q YYYY"];
const FIRST_DATE = "D. MMM YYYY";
const EXAMPLE = "2026-03-05";
const spelled = (text) => /YY|M|D|Q/.test(text);

export function DateFormat({ value, onChange, st }) {
  const tr = useTr();
  const locale = useLanguage(undefined);
  const own = !!value && value !== "auto" && !DATES.includes(value);
  const example = (format) => dateWriter(locale, format)(EXAMPLE);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <select aria-label={tr("Date format")} style={st.select} value={own ? "own" : value || "auto"} onChange={(e) => onChange(e.target.value === "own" ? FIRST_DATE : e.target.value)}>
        <option value="auto">{tr("Auto")}</option>
        {DATES.map((d) => <option key={d} value={d}>{d === "Q YYYY" ? example(d) : `${d} (${example(d)})`}</option>)}
        <option value="own">{tr("A pattern of your own")}</option>
      </select>
      {own && (
        <label>
          <span style={st.fieldLabel}>{tr("Pattern")}</span>
          <Typed style={st.input} label={tr("Pattern")} value={value} right={spelled} onChange={onChange} />
          <span style={{ display: "block", fontSize: 11, marginTop: 4, color: "var(--havn-text-secondary)" }}>
            {tr("5 March 2026 is written {date}. YYYY is the year, MM or MMM the month, DD the day and Q the quarter.", { date: example(value) })}
          </span>
        </label>
      )}
    </div>
  );
}

/** A pattern is taken when it says something, and stays in the field while it is half written. */
function Typed({ value, right, onChange, label, style }) {
  const [draft, setDraft] = useState(null);
  return (
    <input
      aria-label={label}
      style={{ ...style, fontFamily: "var(--havn-font-mono)" }}
      value={draft ?? value}
      onChange={(e) => {
        setDraft(e.target.value);
        if (right(e.target.value)) onChange(e.target.value);
      }}
      onBlur={() => setDraft(null)}
    />
  );
}

/** How each column of a table is written: `formats` by the names of the columns. */
export function ColumnFormats({ columns, dates, numeric, formats, onChange, currency, st, color = "#257de0" }) {
  const tr = useTr();
  const [open, setOpen] = useState(null);
  const there = columns;
  const set = (column, patch) => {
    const next = Object.fromEntries(Object.entries({ ...formats?.[column], ...patch }).filter(([, v]) => v !== undefined && v !== "" && v !== "auto"));
    const { [column]: _, ...others } = formats || {};
    const all = Object.keys(next).length ? { ...others, [column]: next } : others;
    onChange(Object.keys(all).length ? all : undefined);
  };
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <select aria-label={tr("Column to format")} style={st.select} value={there.includes(open) ? open : ""} onChange={(e) => setOpen(e.target.value || null)}>
        <option value="">{tr("Choose a column")}</option>
        {there.map((c) => <option key={c} value={c}>{formats?.[c] ? `${c} ✓` : c}</option>)}
      </select>
      {dates.includes(open) && <DateFormat st={st} value={formats?.[open]?.date} onChange={(date) => set(open, { date })} />}
      {numeric.includes(open) && !dates.includes(open) && <NumberFormat st={st} currency={currency} value={formats?.[open] || {}} onChange={(patch) => set(open, patch)} />}
      {there.includes(open) && (
        <>
          <label>
            <span style={st.fieldLabel}>{tr("Heading")}</span>
            <input style={st.input} value={formats?.[open]?.name || ""} placeholder={open} onChange={(e) => set(open, { name: e.target.value || undefined })} />
          </label>
          <div style={{ display: "flex", gap: 8 }}>
            <label style={{ flex: 1 }}>
              <span style={st.fieldLabel}>{tr("Stands")}</span>
              <select style={st.select} value={formats?.[open]?.align || ""} onChange={(e) => set(open, { align: e.target.value || undefined })}>
                <option value="">{tr("As usual")}</option>
                <option value="left">{tr("Left")}</option>
                <option value="center">{tr("In the middle")}</option>
                <option value="right">{tr("Right")}</option>
              </select>
            </label>
            <label style={{ flex: 1 }}>
              <span style={st.fieldLabel}>{tr("Width in pixels")}</span>
              <input type="number" min={40} max={800} step={10} style={st.input} value={formats?.[open]?.width ?? ""} placeholder={tr("Auto")} onChange={(e) => set(open, { width: Number(e.target.value) || undefined })} />
            </label>
          </div>
          {numeric.includes(open) && (
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
              <input type="checkbox" checked={!!formats?.[open]?.bar} onChange={(e) => set(open, { bar: e.target.checked ? color : undefined })} />
              {tr("A bar behind each number")}
              {formats?.[open]?.bar && <ColorField aria-label={tr("Color of the bar")} value={formats[open].bar} style={{ width: 28, height: 24 }} onChange={(bar) => set(open, { bar })} />}
            </label>
          )}
        </>
      )}
    </div>
  );
}
