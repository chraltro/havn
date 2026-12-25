import React from "react";
import { st } from "./styles";

export function ParameterRow({ paramValues, setParamValue, runQuery, detectedParams }) {
  return (
    <div style={st.paramRow}>
      <span
        style={st.paramLabel}
        title={"Named parameters are bound server-side as prepared-statement values (no string interpolation). Numbers and true/false are sent typed; everything else is sent as text. Cast in SQL when needed, e.g. $day::DATE."}
      >
        Parameters
      </span>
      {detectedParams.map((name) => (
        <label key={name} style={st.paramItem}>
          <span style={st.paramName}>${name}</span>
          <input
            value={paramValues[name] ?? ""}
            onChange={(e) => setParamValue(name, e.target.value)}
            // Fill in the value, press Enter, see rows: no trip back
            // to the editor or the mouse just to run.
            onKeyDown={(e) => {
              if (e.key === "Enter") { e.preventDefault(); runQuery(); }
            }}
            placeholder="value"
            style={st.paramInput}
            spellCheck={false}
            aria-label={`Value for parameter ${name}`}
          />
        </label>
      ))}
    </div>
  );
}
