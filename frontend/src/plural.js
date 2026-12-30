import { $locale, $own } from "./words";

/** One and several of each thing that is counted, in Norwegian. */
const NOUNS = {
  commit: ["commit", "commiter"],
  export: ["eksport", "eksporter"],
  file: ["fil", "filer"],
  source: ["kilde", "kilder"],
  column: ["kolonne", "kolonner"],
  day: ["dag", "dager"],
  "downstream model": ["modell etter den", "modeller etter den"],
  entry: ["oppføring", "oppføringer"],
  event: ["hendelse", "hendelser"],
  failure: ["feil", "feil"],
  issue: ["merknad", "merknader"],
  job: ["jobb", "jobber"],
  match: ["treff", "treff"],
  model: ["modell", "modeller"],
  place: ["sted", "steder"],
  row: ["rad", "rader"],
  run: ["kjøring", "kjøringer"],
  stream: ["strøm", "strømmer"],
  table: ["tabell", "tabeller"],
  violation: ["brudd", "brudd"],
  widget: ["flis", "fliser"],
};
const norwegian = (word) => ($locale() === "nb" ? NOUNS[word] : null);

/** The word as it stands after a number: "row" for one, "rows" for any other. */
export const noun = (n, word) => norwegian(word)?.[Number(n) === 1 ? 0 : 1] ?? (Number(n) === 1 ? word : /[^aeiou]y$/.test(word) ? `${word.slice(0, -1)}ies` : `${word}${/(s|x|ch|sh)$/.test(word) ? "es" : "s"}`);

/** "1 row", "1,234 rows". */
export const many = (n, word) => `${Number(n).toLocaleString($own())} ${noun(n, word)}`;
