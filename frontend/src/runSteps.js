import { many } from "./plural";
import { $f } from "./words";

const COUNTED = {
  ingest: (n) => $f("loads {0}", [many(n, "source")]),
  transform: (n) => $f("builds {0}", [many(n, "model")]),
  export: (n) => $f("runs {0}", [many(n, "export")]),
};

/** What the button that runs everything is called: whether anything leaves the house is part of its name. */
export const runLabel = (steps) => (steps?.export ? "Run and export" : "Run pipeline");

/** What it starts, in one line. `steps` are the counts of the server, or null before they are read. */
export function runSays(steps) {
  if (!steps) return "Loads the sources, builds the models and runs the exports";
  const parts = Object.keys(COUNTED).filter((step) => steps[step]).map((step) => COUNTED[step](steps[step]));
  if (!parts.length) return "There is nothing to run yet";
  const said = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0];
  return `${said[0].toUpperCase()}${said.slice(1)}. ${steps.export ? "The exports send data out." : "Nothing is sent out."}`;
}
