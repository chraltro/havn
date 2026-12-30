import { useEffect, useState } from "react";
import { shownColor } from "../charts/style";
import { useProjectCurrency } from "../useProjectCurrency";
import ColorField from "../looks/ColorField";
import { useTr } from "../widgetEditorCopy";
import { st } from "./styles";

/* The small fields the editor's panels share. */

/** What the grey of the rest looks like in a colour field, which takes no variables. */
export const REST_GREY = "#7b8088";

/** What `patch` changes, under the names the settings are saved by. */
export const named = (patch, names) => Object.fromEntries(Object.entries(patch).map(([k, v]) => [names[k], v]));

/** A colour of its own, and the way back to the usual one. */
export function PlainColor({ label, value, usual, onChange, of }) {
  const tr = useTr();
  const [seen, setSeen] = useState(null);
  // What is in use now, read from the preview, where nobody has chosen another.
  useEffect(() => {
    if (value) return;
    const at = document.querySelector(`.havn-widget-preview ${of[0]}`);
    const rgb = at && /^rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)/.exec(getComputedStyle(at)[of[1]]);
    setSeen(rgb && rgb[4] !== "0" ? `#${rgb.slice(1, 4).map((n) => Number(n).toString(16).padStart(2, "0")).join("")}` : null);
  });
  return (
    <>
      <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--havn-text)" }}>
        {label}
        <ColorField value={shownColor(value) || seen || usual} unset={!value} style={st.swatch} onChange={(hex) => onChange(hex)} />
      </label>
      {value && <button style={st.addSmallBtn} onClick={() => onChange(null)}>{tr("Reset")}</button>}
    </>
  );
}

/** One small choice about a column, with what it is for over it. */
export const ColumnSetting = ({ label, children }) => (
  <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
    <span style={{ fontSize: 10, color: "var(--havn-text-secondary)" }} aria-hidden="true">{label}</span>
    {children}
  </div>
);

/** Empty follows the project, whose currency stands there in grey. */
export function CurrencyField({ value, onChange, style }) {
  const tr = useTr();
  const used = useProjectCurrency();
  return (
    <input
      aria-label={tr("Currency code")}
      title={used ? undefined : tr("Three letters, such as NOK. Without them the amount says no currency.")}
      style={style}
      value={value || ""}
      maxLength={3}
      placeholder={used || tr("Code")}
      onChange={(e) => onChange(e.target.value.toUpperCase() || undefined)}
    />
  );
}
