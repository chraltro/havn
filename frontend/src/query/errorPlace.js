const ECHO = /^LINE (\d+): (.*)\n( *)\^/m;
const NAMED = /^Line (\d+): /gm;

const linesIn = (text) => text.split("\n").length;

/**
 * An error about one statement, told in the lines of the whole box it stands in.
 * `asked` is {text: all of the box, start: where the statement begins in it}.
 * Gives the message, and the places it names: [{line, col, source}], where `source` is what stood on the line.
 */
export function placeInBox(message, asked) {
  if (!message || !asked) return { message, places: [] };
  const above = linesIn(asked.text.slice(0, asked.start)) - 1;
  const first = asked.start - (asked.text.lastIndexOf("\n", asked.start - 1) + 1);
  const all = asked.text.split("\n");
  const places = [];
  const add = (line, col) => {
    if (line <= all.length && !places.some((p) => p.line === line)) places.push({ line, col, source: all[line - 1] });
  };
  let said = message.replace(NAMED, (_, n) => { add(Number(n) + above, 1); return `Line ${Number(n) + above}: `; });
  said = said.replace(ECHO, (whole, n, echoed, pad) => {
    const line = Number(n) + above;
    const cut = echoed.startsWith("...");
    const col = pad.length - `LINE ${n}: `.length + 1 + (n === "1" ? first : 0);
    add(line, cut || col < 1 ? 1 : col);
    const moved = `LINE ${line}: `.length - `LINE ${n}: `.length;
    return `LINE ${line}: ${echoed}\n${" ".repeat(pad.length + moved)}^`;
  });
  return { message: said, places };
}

/** {line: what is wrong}, for the places whose line still reads as it did. */
export function marksOf(places, text, what) {
  const lines = text.split("\n");
  return Object.fromEntries(places.filter((p) => lines[p.line - 1] === p.source).map((p) => [p.line, what]));
}
