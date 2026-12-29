import { useCopy } from "../context";
import { when, whole } from "../format";
import type { Drill } from "../types";

type Node = Drill["chain"][number];

/** The height of a box, and of the room between two rows of them. */
const [BOX, GAP] = [64, 34];
/** The least width of a box, which decides when the way is wider than the page. */
const LEAST = 128;

/** The boxes in rows: each one under all it is made from, with the number itself last. */
export function rowsOf(chain: Node[]): { rows: string[][]; lines: [string, string][] } {
  const from = new Map(chain.map((n) => [n.name, (n.from ?? []).filter((f) => f !== n.name && chain.some((c) => c.name === f))]));
  const depth = new Map<string, number>();
  const at = (name: string, above: string[] = []): number => {
    const known = depth.get(name);
    if (known !== undefined) return known;
    const found = Math.max(-1, ...from.get(name)!.filter((f) => !above.includes(f)).map((f) => at(f, [...above, name]))) + 1;
    depth.set(name, found);
    return found;
  };
  chain.forEach((n) => at(n.name));
  const lines = chain.flatMap((n) => from.get(n.name)!.map((f): [string, string] => [f, n.name]));
  const ends = chain.filter((n) => !lines.some(([f]) => f === n.name)).map((n): [string, string] => [n.name, ""]);
  const rows: string[][] = [];
  chain.forEach((n) => (rows[depth.get(n.name)!] ??= []).push(n.name));
  // A box stands under those it is made from, so that few lines cross.
  rows.forEach((row, i) => {
    if (!i) return;
    const place = (name: string) => {
      const over = from.get(name)!.map((f) => (rows[depth.get(f)!].indexOf(f) + 0.5) / rows[depth.get(f)!].length);
      return over.reduce((a, b) => a + b, 0) / (over.length || 1);
    };
    const held = new Map(row.map((name) => [name, place(name)]));
    row.sort((a, b) => held.get(a)! - held.get(b)!);
  });
  return { rows: [...rows, [""]], lines: [...lines, ...ends] };
}

/** The way a number came from its sources, drawn: a box for each table, and lines from what it is made from. */
export default function Way({ chain, number }: { chain: Node[]; number: string }) {
  const { locale, t } = useCopy();
  const { rows, lines } = rowsOf(chain);
  const place = new Map(rows.flatMap((row, y) => row.map((name, x): [string, { x: number; y: number }] => [name, { x: ((x + 0.5) / row.length) * 100, y }])));
  const height = rows.length * BOX + (rows.length - 1) * GAP;
  const most = Math.max(...rows.map((r) => r.length));
  const top = (y: number) => y * (BOX + GAP);
  return (
    <div className="sv-way" tabIndex={0} role="group" aria-label={t("drill.chain")}>
      <div style={{ height, minWidth: most * LEAST }}>
        <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" aria-hidden="true">
          {lines.map(([from, to]) => {
            const [a, b] = [place.get(from)!, place.get(to)!];
            const [y1, y2] = [top(a.y) + BOX, top(b.y) - 5];
            const bend = y2 - GAP / 2;
            return <path key={`${from} ${to}`} d={`M${a.x} ${y1} L${a.x} ${bend - 8} C${a.x} ${bend + 6} ${b.x} ${bend - 6} ${b.x} ${bend + 8} L${b.x} ${y2}`} />;
          })}
        </svg>
        <ol>
          {rows.flatMap((row, y) =>
            row.map((name) => {
              const node = chain.find((n) => n.name === name);
              const about = node && [node.row_count !== null && t("drill.chain_rows", { rows: whole(locale, node.row_count) }), node.last_built_at && when(locale, node.last_built_at)].filter(Boolean).join(", ");
              return (
                <li key={name} className={node ? undefined : "sv-way-number"} title={node && [node.words, node.name].filter(Boolean).join("\n")} style={{ top: top(y), left: `${place.get(name)!.x}%`, width: `calc(${100 / row.length}% - 10px)`, height: BOX }}>
                  {y > 0 && <i aria-hidden="true" />}
                  <span>{node ? (node.short ?? node.words ?? node.label) : number}</span>
                  {about && <small>{about}</small>}
                </li>
              );
            }),
          )}
        </ol>
      </div>
    </div>
  );
}
