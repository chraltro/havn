import { $locale } from "./words";
import { changeText, timeBeside } from "./simple/parts/Tile";
import { tr } from "./simple/strings";
import { amountIn } from "./simple/format";
import { alsoText, besideFigure, largest, readOn, saidAlready, unfinishedText } from "./simple/summary";

const LOCALE = $locale();
const say = (id, words) => tr(LOCALE, id, words);
/** They say the number themselves. */
const SAYS_IT = ["gauge", "progress", "bullet", "sparkline"];

/** One sentence after the other, and nothing after one that stands alone. */
const together = (parts) => parts.filter(Boolean).map((part, i, all) => (i < all.length - 1 && !/[.!?]$/.test(part) ? `${part}.` : part)).join(" ");

/** The numbers beside the first. Many of them are in the chart, and only the next one is said. */
const alsoOf = (tile) => {
  const also = tile.form === "table" ? [] : tile.figure.also || [];
  return also.length > 4 ? also.slice(0, 1) : also;
};

/** The number a saved answer has over its chart in the simple view, with what it is of. Null when it has none. */
export function figureText(widget, tile) {
  const own = tile?.figure;
  if (!own || widget.config?.showFigure === false || widget.widget_type === "kpi" || SAYS_IT.includes(widget.chart_type)) return null;
  const write = (value, unit = tile.unit) => amountIn(LOCALE, tile.amounts, value, unit);
  const figure = largest(LOCALE, own, write);
  if (!figure) return null;
  const at = timeBeside(LOCALE, { ...tile, ...own }, figure.said);
  return {
    value: figure.text,
    span: [readOn(figure.said.join(", "), at && !saidAlready(figure.said, at) ? at : null), figure.among].filter(Boolean).join(", "),
    more: together([
      own.value != null && besideFigure(LOCALE, own.of, write(own.value), own.share, own.lead),
      tile.change && changeText(LOCALE, say, tile.change, { ...tile, look: { amounts: tile.amounts } }),
      ...alsoOf(tile).map((a) => a.when
        ? say("figure.also_when", { label: a.label, when: a.when, value: write(a.value, a.unit), first: a.first, own: write(a.own) })
        : alsoText(LOCALE, a, write(a.value, a.unit))),
    ]),
  };
}

/** What a reader has to know about the numbers: what is missing from them, and a month that is not over. */
export function figureNotes(widget, tile) {
  const own = tile?.figure;
  // SQL of its own has no figure over it, but may hold fewer months than the period.
  if (!own) return [tile?.top, tile?.covers].filter(Boolean);
  const running = own.unfinished && !own.so_far && !tile.covers && widget.widget_type === "chart" && !["bars", "pie"].includes(tile.form);
  return [tile.top, own.left_out, tile.covers, running && unfinishedText(LOCALE, own.unfinished, tile.grain)].filter(Boolean);
}

export default function WidgetFigure({ widget, tile }) {
  const said = figureText(widget, tile);
  if (!said) return null;
  return (
    <div style={widget.widget_type === "table" ? st.over : st.row} title={[said.value, said.span, said.more].filter(Boolean).join(". ")}>
      <span style={st.value}>{said.value}</span>
      <span style={st.span}>{said.span}</span>
      {said.more && <span className="havn-cut" style={st.more}>{said.more}</span>}
    </div>
  );
}

export function WidgetNotes({ widget, tile }) {
  const notes = figureNotes(widget, tile).join(" ");
  return notes ? <div className="havn-cut" style={st.notes} title={notes}>{notes}</div> : null;
}

const cut = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };
const row = { display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: "0 10px", padding: "8px 14px 0", fontSize: 12, color: "var(--havn-text-secondary)", flexShrink: 0, minWidth: 0 };
const st = {
  row,
  over: { ...row, paddingBottom: 8 },
  value: { fontSize: 22, fontWeight: 600, color: "var(--havn-text)", whiteSpace: "nowrap" },
  span: { minWidth: 0 },
  more: { flex: "1 1 240px", minWidth: 0, overflow: "hidden", display: "-webkit-box", WebkitBoxOrient: "vertical", WebkitLineClamp: 2 },
  notes: { ...cut, padding: "0 14px 6px", fontSize: 12, color: "var(--havn-text-secondary)", flexShrink: 0 },
};
