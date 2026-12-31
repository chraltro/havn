import { useCallback, useMemo, useRef, useState, type Ref } from "react";
import { cartesian, combo, boxes, fits, histogram, lines, lyingBars, lyingHeight, lyingStill, waterfall } from "./Cartesian";
import { useDressed } from "./brand";
import { analyzeColumns, numberIn, plotted, textOf, withoutOrder } from "./columns";
import type { Locale } from "./format";
import type { Left } from "./fold";
import type { Line } from "./Tooltip";
import { Marked } from "./marks";
import Frame, { type Drawing } from "./Frame";
import { bullet, gauge, progress, radar, sparkline } from "./Meters";
import { useScale } from "./onPage";
import type { Input } from "./plot";
import { askOf, useMapOf } from "./geo";
import { placesOnMap } from "./Map";
import { bubble, scatter } from "./Points";
import { funnel, heatmap, pie, sankey, treemap } from "./Shares";
import { measureOf } from "./measure";
import { TITLED } from "./shared";
import { unsaid } from "./rounding";
import { coin, colorsOf, slotsOf, numbers, oneColor, ownColor, usualText } from "./style";
import type { Cell, ChartConfig, ChartType, Row } from "./types";
import { word } from "./words";

type Draw = (input: Input, width: number, height: number) => Drawing | string;

const DRAW: Record<ChartType, Draw> = {
  bar: (i, w, h) => cartesian(i, i.config.overTime && !fits(i.rows.length, w, i.y.length) ? "line" : "bar", w, h),
  grouped: (i, w, h) => cartesian(i, "bar", w, h),
  line: lines,
  area: (i, w, h) => cartesian(i, "area", w, h),
  stacked: (i, w, h) => cartesian(i, "stacked", w, h),
  stacked100: (i, w, h) => cartesian(i, "stacked100", w, h),
  // One place has no area.
  stacked_area: (i, w, h) => cartesian(i, i.rows.length === 1 ? "stacked" : "stacked_area", w, h),
  hbar: lyingBars,
  combo,
  waterfall,
  histogram,
  boxplot: boxes,
  scatter,
  bubble,
  pie: (i, w, h) => pie(i, w, h, false),
  donut: (i, w, h) => pie(i, w, h, true),
  treemap,
  map: placesOnMap,
  heatmap,
  funnel,
  sankey,
  gauge,
  progress,
  bullet,
  sparkline,
  radar,
};

export interface ChartProps {
  /** One of CHART_TYPES. Anything else is drawn as columns. */
  type: string;
  columns: string[];
  rows: Row[];
  /** Indexes of the column along the axis and those drawn over it. Worked out from the data when left out. */
  x?: number;
  y?: number[];
  config?: ChartConfig | null;
  /** The word for the piece that holds the names not shown, and what it is made of. */
  rest?: string | null;
  left?: Left | null;
  /** What the numbers are, for a reader who cannot see the chart. */
  name?: string;
  /** What stands over the chart of what its numbers are. Worked out from the columns when left out; null says nothing. */
  measure?: string | null;
  /** What the numbers are counted in, and whether the page has said it beside the chart. */
  unit?: string | null;
  unitSaid?: boolean;
  locale?: Locale;
  /** In pixels. With `fill` it is the least, and the chart takes the room its frame has. */
  height?: number;
  fill?: boolean;
  /** On a screen nobody scrolls: a list too long for its room is cut there, and says so. */
  still?: boolean;
  /** More to say in the box at a mark, from the cell it stands for. */
  also?: (raw: Cell) => Line[];
  /** Size of the text in pixels, before the widget's own `textSize` makes it smaller or larger. */
  text?: number;
  print?: number;
  /** Called with the name of the column along the axis and the cell of what was clicked, as it came. */
  /** What the names are names of, when other charts on the page may have the same ones: each keeps its colour. */
  named?: string | null;
  onPick?: (column: string, value: Cell, part?: string) => void;
  /** What the query calls each of `columns`, where they have other names here. */
  source?: string[];
  svg?: Ref<SVGSVGElement>;
}

const NOTHING: ChartConfig = {};
const MAP_HEIGHT = 380;

/** What a chart of one number is of, for a kind that has no axis to say it at. Of several, the legend says it. */
function ownMeasure(kind: ChartType, { columns, rows, cols, x, y, config }: Input, name: string, unit?: string | null, unitSaid?: boolean): string | undefined {
  const lies = kind === "hbar" || kind === "waterfall";
  if (!rows.length || TITLED.includes(kind) || config.byName || config.yAxisLabel || (lies && (y.length > 1 || config.xAxisLabel))) return undefined;
  const shown = (kind === "radar" ? y : y.slice(0, 1)).filter((i) => cols[i]?.isNumeric);
  // One number alone is its own name in the legend, and a chart of names has none to give.
  return shown.length === 1 && (shown[0] !== x || columns.length === 1) ? measureOf({ label: columns[shown[0]], unit: coin(config) ?? unit, unitSaid: !!coin(config) || unitSaid, title: name }) : undefined;
}

/** The lines of the box at a mark, without what somebody has asked it to leave out. */
const tipLines = (lines: Line[], look: ChartConfig): Line[] =>
  lines.filter((l) => !(l.total && look.tipTotal === false)).map((l) => (look.tipShare === false ? { ...l, share: undefined, of: undefined } : l));

/** The drawing without the series somebody has switched off in the legend. The others keep their colours, and the legend all its names. */
function switched(all: Drawing, input: Input, off: string[], again: (less: Input) => Drawing | string): Drawing {
  const series = input.y.map((i) => input.columns[i]);
  if (!all.keys || series.length < 2) return all;
  const keys = all.keys.map((k) => (series.includes(k.name) ? { ...k, off: off.includes(k.name) } : k));
  const y = input.y.filter((i) => !off.includes(input.columns[i]));
  if (!y.length || y.length === series.length) return { ...all, keys };
  const colors = Object.fromEntries(all.keys.map((k) => [k.name, k.color]));
  const less = again({ ...input, y, paint: (shown) => (n) => colors[n] ?? input.paint(shown)(n) });
  return typeof less === "string" ? { ...all, keys } : { ...less, keys };
}

/** Any chart a dashboard can hold, from the rows of its query. */
export default function Chart({ type, columns, rows, x, y, config: given, rest, left, named, name = "", measure, unit, unitSaid, locale = "en", height = 240, fill = false, still, also, text: usual = usualText(), print, onPick, source = columns, svg }: ChartProps) {
  const slots = useRef(new Map<string, number>());
  const look = useDressed(given) ?? NOTHING;
  const scale = useScale(look.textSize);
  const text = usual * scale;
  const kind = (type in DRAW ? type : "bar") as ChartType;
  const settled = useMemo<Input>(() => {
    const cols = analyzeColumns(columns, rows, look.readAs);
    const found = plotted(cols);
    const over = y?.filter((i) => i < columns.length);
    // Groups are drawn without the number they are sorted by, and have the colours of their whole names.
    const whole = new Map<string, string>();
    for (const c of cols.filter((c) => !c.isNumeric && !c.isTemporal)) {
      const cells = rows.map((r) => r[c.index]).filter((v) => v !== null && v !== "");
      const names = cells.map(String);
      withoutOrder(cells.map((v) => textOf(v, locale)), rest).forEach((n, i) => n !== names[i] && whole.set(n, names[i]));
    }
    const drawn = over?.length ? over : found.y;
    // Several numbers can be of different things, and are written each for itself.
    const beside = drawn.length === 1 ? rows.map((r) => numberIn(r[drawn[0]])) : undefined;
    const own = look.seriesColors && whole.size ? Object.fromEntries([...whole].flatMap(([n, w]) => (ownColor(look, w) ? [[n, ownColor(look, w)!]] : []))) : null;
    return {
      columns,
      rows,
      cols,
      x: x !== undefined && x < columns.length ? x : found.x,
      // A cloud of points for one number is enough until more are asked for.
      y: over?.length ? over : kind === "scatter" ? found.y.slice(0, 1) : found.y,
      config: own ? { ...look, seriesColors: { ...look.seriesColors, ...own } } : look,
      locale,
      num: numbers(locale, look, unsaid(unit), beside),
      name,
      text,
      rest,
      left,
      chosen: x !== undefined,
      hint: named ?? source[x ?? -1],
      above: measure,
      unit,
      paint: (shown) => {
        const names = shown.map((n) => whole.get(n) ?? n);
        // A name that is alone because of a filter keeps the colour it has among the others.
        if (names.length === 1 && !look.byName) return (n) => oneColor(look, whole.get(n) ?? n);
        const colors = colorsOf(look, named ? slotsOf(named, names) : slots.current, names);
        return (n) => colors.get(whole.get(n) ?? n) ?? "var(--hv-rest)";
      },
    };
  }, [columns, rows, x, y, kind, look, locale, name, text, rest, left, named, unit, source, measure]);
  const asked = useMemo(() => (kind === "map" ? askOf(settled) : null), [kind, settled]);
  const map = useMapOf(asked);
  const input = useMemo<Input>(() => (kind === "map" ? { ...settled, x: asked && asked.column >= 0 ? asked.column : settled.x, y: asked && asked.value >= 0 ? [asked.value] : settled.y, places: { asked, map } } : settled), [kind, settled, asked, map]);
  const lies = kind === "hbar";
  const [off, setOff] = useState<string[]>([]);
  const names = input.y.map((i) => columns[i]);
  const hidden = names.filter((n) => off.includes(n));
  const onKey = (name: string, alone: boolean) => {
    const next = alone ? names.filter((n) => n !== name) : hidden.includes(name) ? hidden.filter((n) => n !== name) : [...hidden, name];
    // The last one stays, and what is alone brings the others back when it is pressed twice again.
    setOff(next.length >= names.length || (alone && hidden.length === names.length - 1 && !hidden.includes(name)) ? [] : next);
  };
  const how = lies && still && fill ? lyingStill : DRAW[kind];
  const draw = useCallback((w: number, h: number) => {
    // A column without a single value is not a column that is missing.
    const without = !rows.length || columns.some((_, i) => rows.every((r) => r[i] === null || r[i] === undefined));
    const all = columns.length && rows.length ? how(input, w, h) : "";
    const tried = typeof all === "string" ? all : switched(all, input, off, (less) => how(less, w, h));
    const drawn = typeof tried === "string" && without ? word(locale, "no_data") : tried;
    if (typeof drawn === "string" || !(also || look.tipShare === false || look.tipTotal === false)) return drawn;
    return { ...drawn, stops: drawn.stops.map((s) => ({ ...s, lines: [...tipLines(s.lines, look), ...(also && s.raw !== undefined ? also(s.raw) : [])] })) };
  }, [columns, rows, how, input, locale, also, look, off]);
  return (
    <Marked column={source[input.x]}>
      <Frame
        draw={draw}
        name={name}
        locale={locale}
        measure={measure === undefined ? ownMeasure(kind, input, name, unit, unitSaid) : look.yAxisLabel && TITLED.includes(kind) ? null : measure}
        legend={look.showLegend}
        legendAt={look.legendPosition}
        height={height}
        fill={fill}
        // A map in a list of tiles has no height of its own, and says little in the one a line needs.
        need={lies ? lyingHeight(input) : kind === "map" ? MAP_HEIGHT : 0}
        close={lies && how !== lyingStill ? lyingHeight(input, true) : 0}
        text={text}
        scale={scale}
        print={print}
        onPick={onPick && ((raw, part) => onPick(columns[input.x], raw, ...(part === undefined ? [] : [part])))}
        onKey={onKey}
        svg={svg}
      />
    </Marked>
  );
}
