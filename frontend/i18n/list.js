/* The texts of the engineer view that have no Norwegian yet, and the Norwegian no text uses: node i18n/list.js */
import { readFileSync, readdirSync } from "node:fs";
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

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const nb = JSON.parse(readFileSync(new URL("../src/words.nb.json", import.meta.url), "utf8"));
  const all = texts();
  for (const [t, files] of all) if (!(t in nb)) console.log(JSON.stringify(t), files[0]);
  for (const t of Object.keys(nb)) if (!all.has(t)) console.log("unused", JSON.stringify(t));
}
