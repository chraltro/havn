import { useTr } from "../widgetEditorCopy";
import { st } from "./styles";

/** The lists of the map's settings: the setting, what it is called, and what there is to choose. */
export const MAP_LISTS = [
  ["mapBy", "Drawn as", [["", "Automatic"], ["circles", "Circles"], ["municipality", "Municipalities"], ["region", "Counties and states"], ["country", "Countries"], ["continent", "Continents"]]],
  ["mapLevel", "The names are", [["", "Automatic"], ["continent", "Continents or groups of countries"], ["country", "Countries"], ["region", "Counties or states"], ["municipality", "Municipalities"], ["town", "Towns"], ["postcode", "Postcodes"]]],
];

/** What a map shows, what its places are drawn as, and what the names are where havn guesses wrong. */
export function MapFields({ config, upd }) {
  const tr = useTr();
  const field = (key, called, box) => <label key={key} style={st.fieldLabel}>{tr(called)}{box}</label>;
  const text = (key, called, hint) => field(key, called, (
    <input
      style={st.input}
      key={config[key] || ""}
      defaultValue={config[key] || ""}
      placeholder={tr(hint)}
      onBlur={(e) => upd({ [key]: e.target.value.trim() || undefined })}
      onKeyDown={(e) => e.key === "Enter" && e.target.blur()}
    />
  ));
  return (
    <div style={st.foldBody}>
      {text("mapView", "Shows", "The places in it, or world, Africa, Nordics, Oslo")}
      {MAP_LISTS.map(([key, called, all]) => field(key, called, (
        <select style={st.select} value={config[key] || ""} onChange={(e) => upd({ [key]: e.target.value || undefined })}>
          {all.map(([id, name]) => <option key={id} value={id}>{tr(name)}</option>)}
        </select>
      )))}
      {text("mapCountry", "Country they are in", "Found from the names")}
      <label style={st.check}>
        <input type="checkbox" checked={config.mapNames !== false} onChange={(e) => upd({ mapNames: e.target.checked ? undefined : false })} />
        <span>{tr("Names on the map")}</span>
      </label>
    </div>
  );
}
