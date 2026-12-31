
/*
 * A small picture of what each kind of widget and chart looks like, drawn in
 * the colour of the text beside it. `soft` is the part that stands behind.
 */

const bar = (x, y, h, soft, w = 3.4) => <rect key={`${x},${y}`} x={x} y={y} width={w} height={h} fill="currentColor" opacity={soft ? 0.4 : 1} />;
const line = (d, soft) => <path key={d} d={d} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" opacity={soft ? 0.4 : 1} />;
const area = (d, soft) => <path key={d} d={d} fill="currentColor" opacity={soft ? 0.3 : 0.6} />;
const dot = (cx, cy, r = 1.5, soft) => <circle key={`${cx},${cy}`} cx={cx} cy={cy} r={r} fill="currentColor" opacity={soft ? 0.45 : 1} />;
const ring = (r, width, share, soft) => (
  <circle key={`${r},${share}`} cx="12" cy="9" r={r} fill="none" stroke="currentColor" strokeWidth={width} pathLength="100" strokeDasharray={`${share} 100`} transform="rotate(-90 12 9)" opacity={soft ? 0.35 : 1} />
);

const PICTURES = {
  bar: [bar(3, 9, 7), bar(8, 5, 11), bar(13, 7, 9), bar(18, 2, 14)],
  grouped: [bar(3, 8, 8), bar(6.4, 5, 11, true), bar(13, 4, 12), bar(16.4, 9, 7, true)],
  stacked: [bar(3, 9, 7), bar(3, 5, 4, true), bar(10, 7, 9), bar(10, 2, 5, true), bar(17, 10, 6), bar(17, 6, 4, true)],
  stacked100: [bar(3, 9, 7), bar(3, 2, 7, true), bar(10, 6, 10), bar(10, 2, 4, true), bar(17, 11, 5), bar(17, 2, 9, true)],
  hbar: [bar(3, 2, 3, false, 18), bar(3, 7.5, 3, false, 12), bar(3, 13, 3, false, 7)],
  waterfall: [bar(3, 10, 6), bar(8, 6, 4, true), bar(13, 3, 3, true), bar(18, 3, 13)],
  histogram: [bar(2, 12, 4, false, 4), bar(6, 7, 9, false, 4), bar(10, 2, 14, false, 4), bar(14, 6, 10, false, 4), bar(18, 11, 5, false, 4)],
  combo: [bar(3, 9, 7, true), bar(10, 6, 10, true), bar(17, 8, 8, true), line("M4.5 6 L11.5 3 L18.5 5")],
  line: [line("M3 13 L8 8 L13 10 L21 3")],
  area: [area("M3 16 V13 L8 8 L13 10 L21 3 V16 Z", true), line("M3 13 L8 8 L13 10 L21 3")],
  stacked_area: [area("M3 16 V13 L10 10 L21 11 V16 Z"), area("M3 13 L10 10 L21 11 V4 L10 5 L3 9 Z", true)],
  sparkline: [line("M3 11 L6 8 L9 11 L12 6 L15 9 L18 5 L21 7"), dot(21, 7)],
  scatter: [dot(5, 13), dot(8, 9), dot(11, 11), dot(14, 6), dot(18, 7), dot(20, 3)],
  bubble: [dot(6, 12, 2.5), dot(13, 7, 4, true), dot(20, 11, 1.8)],
  pie: [ring(3.6, 7.2, 100, true), ring(3.6, 7.2, 35)],
  donut: [ring(5.5, 3, 100, true), ring(5.5, 3, 35)],
  treemap: [bar(3, 2, 14, false, 9), bar(13, 2, 7, true, 8), bar(13, 10, 6, true, 4.5), bar(18.5, 10, 6, true, 2.5)],
  map: [area("M3 4 L9 2 L15 4 L21 2 V14 L15 16 L9 14 L3 16 Z", true), line("M9 2 V14 M15 4 V16"), dot(12, 8, 2.2)],
  heatmap: [bar(3, 2, 6, true, 5.4), bar(9.3, 2, 6, false, 5.4), bar(15.6, 2, 6, true, 5.4), bar(3, 9, 6, false, 5.4), bar(9.3, 9, 6, true, 5.4), bar(15.6, 9, 6, false, 5.4)],
  funnel: [bar(3, 2, 3.6, false, 18), bar(6, 7, 3.6, false, 12), bar(9, 12, 3.6, false, 6)],
  sankey: [area("M3 2 C12 2 12 4 21 4 V9 C12 9 12 8 3 8 Z"), area("M3 10 C12 10 12 11 21 11 V16 C12 16 12 13 3 13 Z", true)],
  radar: [line("M12 2 L20 7.5 L17 16 H7 L4 7.5 Z", true), area("M12 5 L16.5 8.5 L14 13.5 H9 L6 8 Z")],
  boxplot: [line("M7 2 V16 M17 4 V15", true), bar(4.5, 5, 7, false, 5), bar(14.5, 7, 5, false, 5)],
  gauge: [<path key="b" d="M4 14 A8 8 0 0 1 20 14" fill="none" stroke="currentColor" strokeWidth="3" opacity="0.35" />, <path key="f" d="M4 14 A8 8 0 0 1 14 6.3" fill="none" stroke="currentColor" strokeWidth="3" />],
  progress: [bar(3, 7, 4, true, 18), bar(3, 7, 4, false, 11)],
  bullet: [bar(3, 5, 8, true, 18), bar(3, 7.5, 3, false, 12), bar(16, 4, 10, false, 1.6)],
  kpi: [bar(3, 3, 7, false, 3), bar(7.5, 3, 7, false, 6), bar(15, 3, 7, false, 6), bar(3, 13, 2, true, 11)],
  table: [bar(3, 2, 3, false, 18), bar(3, 7, 2, true, 8), bar(13, 7, 2, true, 8), bar(3, 11, 2, true, 8), bar(13, 11, 2, true, 8), bar(3, 15, 1.6, true, 8), bar(13, 15, 1.6, true, 8)],
  text: [line("M3 3.5 H21"), line("M3 8 H18", true), line("M3 12 H20", true), line("M3 16 H12", true)],
  image: [<rect key="r" x="3" y="2" width="18" height="14" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.4" />, dot(8, 6.5), area("M4 15 L10 9.5 L13 12 L16.5 8 L20 12 V15 Z")],
  divider: [line("M3 9 H21")],
  filter: [line("M3 4 H21"), line("M6.5 9 H17.5"), line("M10 14 H14")],
  custom: [line("M12 3 V15 M6 9 H18")],
};
PICTURES.chart = PICTURES.bar;

/** Every name there is a picture for. */
export const PICTURED = Object.keys(PICTURES);

export default function WidgetIcon({ of, size = 24 }) {
  return (
    <svg width={size} height={(size * 18) / 24} viewBox="0 0 24 18" aria-hidden="true" style={{ flexShrink: 0, display: "block" }}>
      {PICTURES[of] || PICTURES.chart}
    </svg>
  );
}
