/*
 * The texts of the engineer view that have no Norwegian yet, and the Norwegian no text uses: node i18n/list.js
 * What only the pages for several people say is in src/together/words.nb.json, beside them.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { SERVER, wrap, wrapped } from "./wrap.js";
import { SERVER_SAYS } from "../src/serverSays.js";

const SRC = fileURLToPath(new URL("../src", import.meta.url));

export function texts() {
  const all = new Map();
  for (const name of readdirSync(SRC, { recursive: true })) {
    const path = `${SRC}/${name}`.replace(/\\/g, "/");
    if (!wrapped(name.replace(/\\/g, "/"))) continue;
    for (const t of wrap(readFileSync(path, "utf8"), path)?.texts ?? []) all.set(t, [...(all.get(t) ?? []), name]);
  }
  // The themes are read before the words are, so their descriptions are looked up where they are shown.
  for (const [, , t] of readFileSync(`${SRC}/themes.js`, "utf8").matchAll(/description: (["'])(.*?)\1/g)) all.set(t, ["themes.js"]);
  for (const t of [...SERVER, ...SERVER_SAYS]) all.set(t, ["the server"]);
  return all;
}

const read = (name) => JSON.parse(readFileSync(`${SRC}/${name}`, "utf8"));
const TOGETHER = "together/words.nb.json";

/** What is missing from the Norwegian, and what is in it for nothing or in the wrong one of the two files. */
export function differences() {
  const nb = read("words.nb.json");
  const brought = existsSync(`${SRC}/${TOGETHER}`) ? read(TOGETHER) : {};
  const all = texts();
  const theirs = (t) => all.get(t).every((name) => /^together[\\/]/.test(name));
  return {
    missing: [...all].filter(([t]) => !(t in (theirs(t) ? brought : nb))).map(([t, files]) => [t, files[0]]),
    unused: [...Object.keys(nb).filter((t) => !all.has(t) || theirs(t)), ...Object.keys(brought).filter((t) => !all.has(t) || !theirs(t))],
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { missing, unused } = differences();
  for (const [t, file] of missing) console.log(JSON.stringify(t), file);
  for (const t of unused) console.log("unused", JSON.stringify(t));
}
