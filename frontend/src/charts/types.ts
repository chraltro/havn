/** Every chart a saved dashboard can hold, with the words the engineer view shows for it. */
export const CHART_TYPES = [
  { id: "bar", label: "Bar", group: "Basic", desc: "Columns that compare categories. Best below 15 categories." },
  { id: "line", label: "Line", group: "Basic", desc: "Change over time, or along any ordered column." },
  { id: "area", label: "Area", group: "Basic", desc: "A line with the area below it filled. Shows volume over time." },
  { id: "scatter", label: "Scatter", group: "Basic", desc: "Two numbers per row as points. Shows how they relate." },
  { id: "pie", label: "Pie", group: "Basic", desc: "Shares of a whole. Best below 7 categories." },
  { id: "donut", label: "Donut", group: "Basic", desc: "Shares of a whole with the total in the middle. Best below 7 categories." },
  { id: "grouped", label: "Grouped", group: "Basic", desc: "Columns side by side: several numbers per category." },
  { id: "hbar", label: "H-Bar", group: "Basic", desc: "Horizontal bars. Names stay readable with 20 categories or more." },
  { id: "stacked", label: "Stacked", group: "Basic", desc: "Columns that show what each total is made of." },
  { id: "stacked_area", label: "Stacked Area", group: "Basic", desc: "What a total is made of, over time." },
  { id: "stacked100", label: "100% Stacked", group: "Basic", desc: "Each column is 100 percent. Compares shares across categories." },
  { id: "treemap", label: "Treemap", group: "Advanced", desc: "Rectangles sized by value. Takes more categories than a pie." },
  { id: "heatmap", label: "Heatmap", group: "Advanced", desc: "Two categories as a grid, coloured by value." },
  { id: "map", label: "Map", group: "Advanced", desc: "Countries, counties, municipalities, towns or postcodes on a map, or points by latitude and longitude." },
  { id: "funnel", label: "Funnel", group: "Advanced", desc: "What is left after each step." },
  { id: "waterfall", label: "Waterfall", group: "Advanced", desc: "Additions and deductions on the way to a total, which is the last row." },
  { id: "sankey", label: "Sankey", group: "Advanced", desc: "Flow from source to target. Needs source, target and value." },
  { id: "histogram", label: "Histogram", group: "Stats", desc: "How the values of one number are spread." },
  { id: "bubble", label: "Bubble", group: "Stats", desc: "A scatter where a third number sets the size." },
  { id: "radar", label: "Radar", group: "Stats", desc: "Three or more numbers of the same kind on axes from one centre." },
  { id: "boxplot", label: "Box Plot", group: "Stats", desc: "Median, quartiles and outliers per category." },
  { id: "combo", label: "Combo", group: "Advanced", desc: "Columns and a line. Numbers of different size get a panel each." },
  { id: "gauge", label: "Gauge", group: "Cards", desc: "One number between a lowest and a highest." },
  { id: "progress", label: "Progress", group: "Cards", desc: "One number as a share of its goal." },
  { id: "sparkline", label: "Sparkline", group: "Cards", desc: "A small line without axes." },
  { id: "bullet", label: "Bullet", group: "Cards", desc: "One number against its target." },
] as const;

export type ChartType = (typeof CHART_TYPES)[number]["id"];

/** What a saved widget may say about how its chart looks. Every key is optional and may be null. */
export interface ChartConfig {
  /** One of PALETTES, or colours of its own in the order of the series. */
  palette?: string | string[] | null;
  seriesColors?: Record<string, string> | null;
  /** Each mark has the colour its number comes to: colours from the lowest to the highest, and where each begins. */
  valueColors?: { colors: string[]; limits?: number[] | null } | null;
  /** The numbers are earnings: one below zero is a loss, and has a colour of its own. */
  losses?: boolean | null;
  /** The names there were when the colours were settled, so that each keeps its own when a filter takes some of them away. */
  colorNames?: string[] | null;
  /** Columns that are not drawn, and are said in the box at a mark. */
  tipColumns?: string[] | null;
  /** False leaves how much of the whole a mark is, or what a stack comes to, out of that box. */
  tipShare?: boolean | null;
  tipTotal?: boolean | null;
  /** The series are names in the data, and not columns. */
  byName?: boolean;
  /** The rows of a waterfall that stand on the ground as a total. */
  totalBars?: string[] | null;
  /** What a column is read as where its cells say something else: "category", "numeric" or "temporal". */
  readAs?: Record<string, string> | null;
  bgColor?: string | null;
  showGridlines?: boolean | null;
  /** The key to the colours of several series. It is there unless this is false. */
  showLegend?: boolean | null;
  /** False takes away the number a saved answer has over its chart. */
  showFigure?: boolean | null;
  /** "bottom", "left" or "right". Above the chart, or to the right of a pie, when left out. */
  legendPosition?: string | null;
  gridlineStyle?: string | null;
  gridlineColor?: string | null;
  numberFormat?: string | null;
  decimalPrecision?: number | null;
  /** What one of the numbers stands for: "thousands" writes 1,033,412 as 1,033. */
  displayUnits?: string | null;
  currency?: string | null;
  dateFormat?: string | null;
  showDataLabels?: boolean | null;
  dataLabelFormat?: string | null;
  dataLabelPosition?: string | null;
  /** The series with their numbers written on them. All of them when left out. */
  labelSeries?: string[] | null;
  referenceLines?: { value?: number | string | null; label?: string; color?: string; style?: string }[] | null;
  referenceBands?: { from?: number | string | null; to?: number | string | null; label?: string; color?: string }[] | null;
  comboBarColumns?: string[] | null;
  /** The numbers read against a scale of their own on the right. */
  rightColumns?: string[] | null;
  min?: number | string | null;
  max?: number | string | null;
  target?: number | string | null;
  color?: string | null;
  yMin?: number | string | null;
  yMax?: number | string | null;
  hideXLabels?: boolean | null;
  hideYLabels?: boolean | null;
  xAxisLabel?: string | null;
  yAxisLabel?: string | null;
  /** The text of the chart smaller or larger than it usually is. */
  textSize?: "small" | "large" | "huge" | number | null;
  /** How the numbers on the value axis are written, where they are to be written another way than the others. */
  axisFormat?: string | null;
  /** How the names under the axis stand. Left out, they turn when there is no room for them. */
  labelAngle?: "level" | "lean" | "upright" | null;
  /** The value axis grows ten times for each step. */
  logScale?: boolean | null;
  /** What each stack comes to stands over it. */
  stackTotals?: boolean | null;
  /** How amounts are written on a page for people: whole from a thousand up, always with two decimals, or in thousands. */
  amounts?: "whole" | "ore" | "thousand" | "million" | null;
  /** The palette is the page's own and not one chosen for the chart. */
  branded?: boolean;
  /** The colours of a waterfall: what adds, what takes away and what stands on the ground. */
  stepColors?: { up?: string | null; down?: string | null; total?: string | null } | null;
  /** The rows are periods that follow each other, so the axis starts at 0 and columns there is no room for become a line. */
  overTime?: boolean;
  /** How many names it shows, how many along the axis of a chart that splits them too, and what becomes of the others. */
  rows?: number | null;
  along?: number | null;
  rest?: "together" | "out" | null;
  /** The names in the rows are the ones to show, each with a colour of its own. */
  settled?: boolean;
  /** The numbers are parts of a whole, which is `whole` when it is more than what is drawn. */
  adds?: boolean;
  whole?: number | null;
  /** The first of the series is the sum of the others. Bars that lie down draw them after one another, with the sum past the end. */
  summed?: boolean;
  /** How the places of a map are drawn: "circles", or counted in areas: "continent", "country", "region" or "municipality". Left out, an area is coloured and a town is a circle. */
  mapBy?: string | null;
  /** The piece of the world a map shows: "world", or the name of a place such as "europe", "nordics" or "Oslo". As much as it takes when left out. */
  mapView?: string | null;
  /** What the names are ("continent", "country", "region", "municipality", "town", "postcode"), and the country they are in, where havn guesses wrong. */
  mapLevel?: string | null;
  mapCountry?: string | null;
  /** False leaves the names off the map. */
  mapNames?: boolean | null;
  /** How much one sees through circles and dots, in percent: 0 is solid, 100 leaves the edge. */
  seeThrough?: number | null;
  [key: string]: unknown;
}

export type Cell = unknown;
export type Row = Cell[];
