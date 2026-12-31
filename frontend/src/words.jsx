import { createElement, Fragment } from "react";
import { chosenLanguage } from "./simple/language";
import { SERVER_SAYS } from "./serverSays";

/*
 * The engineer view's texts in the language somebody chose, by their English.
 * The build puts the calls to these in (i18n/wrap.js). A module keeps what it
 * looked up when it was loaded, so the words are read before the view's code
 * and a change of language loads the page again.
 */
let words = null;
// Those of the pages for several people, where there are any (parts.js).
const BROUGHT = import.meta.glob("./together/words.nb.json");

export const engineerLanguage = () => (chosenLanguage() === "nb" ? "nb" : "en");

/** Reads the words of the chosen language. A page that cannot get them is in English. */
export async function readWords() {
  const files = [() => import("./words.nb.json"), ...Object.values(BROUGHT)];
  const read = () => Promise.all(files.map((file) => file().then((m) => m.default)));
  words = engineerLanguage() === "nb" ? await read().then((all) => Object.assign({}, ...all), () => null) : null;
  document.documentElement.lang = $locale();
}

/** The language the words are in, for what writes numbers, dates and periods itself. */
export const $locale = () => (words ? "nb" : "en");
export const $tag = () => (words ? "nb-NO" : "en-GB");

const PLACE = /\{(\d+)(?:\|([^|}]*)\|([^}]*))?\}/;
// A count, or the ending English puts on the word: nothing for one, "s" for others.
const one = (v) => ["1", ""].includes(String(v ?? "").trim());

/** `said` in pieces, with `args` in their places. "{0|rad|rader}" is the first word for one and the second for others. */
function pieces(said, args) {
  const cut = said.split(PLACE);
  const out = [];
  for (let i = 0; i < cut.length; i += 4) {
    if (cut[i]) out.push(cut[i]);
    if (cut[i + 1] !== undefined) out.push(cut[i + 2] === undefined ? args[cut[i + 1]] : one(args[cut[i + 1]]) ? cut[i + 2] : cut[i + 3]);
  }
  return out;
}

/** How numbers and dates are written: as the browser does it, or in Norwegian with the words. */
export const $own = () => (words ? "nb-NO" : undefined);

/** A text alone. */
export const $t = (en) => words?.[en] ?? en;
/** A text with values in it, as text. */
export const $f = (en, args) => pieces($t(en), args).map((x) => (x === null || x === undefined || x === false ? "" : String(x))).join("");
/** A text with values and elements in it, for the page. */
export const $p = (en, args) => createElement(Fragment, null, ...pieces($t(en), args));

const plain = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
let patterns;
/** A text the server wrote in English, in the chosen language where it is one of those it is known to write. */
export function $said(en) {
  if (!words || !en) return en;
  if (words[en]) return words[en];
  patterns ??= SERVER_SAYS.filter((t) => t.includes("{")).map((t) => [t, new RegExp(`^${t.split(/\{\d+\}/).map(plain).join("([^]+?)")}$`)]);
  for (const [t, is] of patterns) {
    const found = is.exec(en);
    // A sentence can hold another one; a name on its own is left as it is.
    if (found) return $f(t, found.slice(1).map((x) => (x.includes(" ") ? $said(x) : x)));
  }
  return en;
}
