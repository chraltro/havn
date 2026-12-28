import { useCallback, useMemo, useRef, type Ref } from "react";
import { cartesian, combo, boxes, fits, histogram, lyingBars, lyingHeight, lyingStill, waterfall } from "./Cartesian";
import { analyzeColumns, plotted } from "./columns";
import type { Locale } from "./format";
import type { Left } from "./fold";
import Frame, { type Drawing } from "./Frame";
import { bullet, gauge, progress, radar, sparkline } from "./Meters";
import type { Input } from "./plot";
import { bubble, scatter } from "./Points";
import { funnel, heatmap, pie, sankey, treemap } from "./Shares";
import { colorsOf, numbers, oneColor, textScale } from "./style";
import type { Cell, ChartConfig, ChartType, Row } from "./types";
import { word } from "./words";

type Draw = (input: Input, width: number, height: number) => Drawing | string;

const DRAW: Record<ChartType, Draw> = {
  bar: (i, w, h) => cartesian(i, i.config.overTime && !fits(i.rows.length, w, i.y.length) ? "line" : "bar", w, h),
  grouped: (i, w, h) => cartesian(i, "bar", w, h),
  line: (i, w, h) => cartesian(i, "line", w, h),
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
  locale?: Locale;
  /** In pixels. With `fill` it is the least, and the chart takes the room its frame has. */
  height?: number;
  fill?: boolean;
  /** On a screen nobody scrolls: a list too long for its room is cut there, and says so. */
  still?: boolean;
  /** Size of the text in pixels, before the widget's own `textSize` makes it smaller or larger. */
  text?: number;
  print?: number;
  /** Called with the name of the column along the axis and the cell of what was clicked, as it came. */
  onPick?: (column: string, value: Cell) => void;
  svg?: Ref<SVGSVGElement>;
}

const NOTHING: ChartConfig = {};

/** Any chart a dashboard can hold, from the rows of its query. */
export default function Chart({ type, columns, rows, x, y, config, rest, left, name = "", locale = "en", height = 240, fill = false, still, text: usual = 12.5, print, onPick, svg }: ChartProps) {
  const slots = useRef(new Map<string, number>());
  const look = config ?? NOTHING;
  const scale = textScale(look.textSize);
  const text = usual * scale;
  const kind = (type in DRAW ? type : "bar") as ChartType;
  const input = useMemo<Input>(() => {
    const cols = analyzeColumns(columns, rows);
    const found = plotted(cols);
    const over = y?.filter((i) => i < columns.length);
    return {
      columns,
      rows,
      cols,
      x: x !== undefined && x < columns.length ? x : found.x,
      // A cloud of points for one number is enough until more are asked for.
      y: over?.length ? over : kind === "scatter" ? found.y.slice(0, 1) : found.y,
      config: look,
      locale,
      num: numbers(locale, look),
      name,
      text,
      rest,
      left,
      paint: (names) => {
        if (names.length === 1) return (n) => oneColor(look, n);
        const colors = colorsOf(look, slots.current, names);
        return (n) => colors.get(n) ?? "var(--hv-rest)";
      },
    };
  }, [columns, rows, x, y, kind, look, locale, name, text, rest, left]);
  const lies = kind === "hbar";
  const how = lies && still && fill ? lyingStill : DRAW[kind];
  const draw = useCallback((w: number, h: number) => (columns.length && rows.length ? how(input, w, h) : word(locale, "no_data")), [columns, rows, how, input, locale]);
  return (
    <Frame
      draw={draw}
      name={name}
      locale={locale}
      legend={look.showLegend}
      height={height}
      fill={fill}
      need={lies ? lyingHeight(input) : 0}
      close={lies && how !== lyingStill ? lyingHeight(input, true) : 0}
      text={text}
      scale={scale}
      print={print}
      onPick={onPick && ((raw) => onPick(columns[input.x], raw))}
      svg={svg}
    />
  );
}
