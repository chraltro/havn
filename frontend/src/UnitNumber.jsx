import React, { useState } from "react";
import { unitSize } from "./charts/style";
import { useTr } from "./widgetEditorCopy";

/** The unit a number on the axis is typed in, as a word, or nothing. */
export function useUnitWord(config) {
  const tr = useTr();
  const said = { 1000: tr("thousand"), 1000000: tr("million"), 1000000000: tr("billion"), 0.01: "%" }[unitSize(config)];
  return said ? ` (${said})` : "";
}

/** A number on the axis of a chart, typed as it is read there: 2,000 on an axis in thousands is two million. */
export default function UnitNumber({ value, onChange, config, ...field }) {
  const [draft, setDraft] = useState(null);
  const size = unitSize(config);
  const shown = value === null || value === undefined || value === "" ? "" : Number((Number(value) / size).toPrecision(12));
  return (
    <input
      type="number"
      {...field}
      value={draft ?? shown}
      onChange={(e) => {
        setDraft(e.target.value);
        onChange(e.target.value === "" ? undefined : Number((Number(e.target.value) * size).toPrecision(12)));
      }}
      onBlur={() => setDraft(null)}
    />
  );
}
