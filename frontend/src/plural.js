/** The word as it stands after a number: "row" for one, "rows" for any other. */
export const noun = (n, word) => (Number(n) === 1 ? word : /[^aeiou]y$/.test(word) ? `${word.slice(0, -1)}ies` : `${word}${/(s|x|ch|sh)$/.test(word) ? "es" : "s"}`);

/** "1 row", "1,234 rows". */
export const many = (n, word) => `${Number(n).toLocaleString()} ${noun(n, word)}`;
