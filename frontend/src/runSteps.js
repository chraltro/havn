const COUNTED = {
  ingest: ["Loads", "source", "sources"],
  transform: ["builds", "model", "models"],
  export: ["runs", "export", "exports"],
};

/** What the button that runs everything is called: whether anything leaves the house is part of its name. */
export const runLabel = (steps) => (steps?.export ? "Run and export" : "Run pipeline");

/** What it starts, in one line. `steps` are the counts of the server, or null before they are read. */
export function runSays(steps) {
  if (!steps) return "Loads the sources, builds the models and runs the exports";
  const parts = Object.keys(COUNTED).filter((step) => steps[step]).map((step) => {
    const [does, one, many] = COUNTED[step];
    return `${does} ${steps[step]} ${steps[step] === 1 ? one : many}`;
  });
  if (!parts.length) return "There is nothing to run yet";
  const said = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0];
  return `${said[0].toUpperCase()}${said.slice(1)}. ${steps.export ? "The exports send data out." : "Nothing is sent out."}`;
}
