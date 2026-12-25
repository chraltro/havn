export interface Line {
  /** Left out where the chart shows one number per place. */
  name?: string;
  value: string;
  color?: string;
}

interface Props {
  x: number;
  y: number;
  width: number;
  height: number;
  head: string;
  lines: Line[];
}

const GAP = 10;

/** The box at the pointer. It stays inside the drawing, and out from under the finger. */
export default function Tooltip({ x, y, width, height, head, lines }: Props) {
  const lone = lines.length === 1 && !lines[0].name;
  const tall = lone ? 52 : 34 + lines.length * 19;
  const over = y - tall - GAP >= 0;
  const side = over ? (x < width * 0.3 ? "start" : x > width * 0.7 ? "end" : "middle") : x < width / 2 ? "right" : "left";
  const top = over ? y - tall - GAP : Math.max(0, Math.min(y - tall / 2, height - tall));
  const left = side === "right" ? x + GAP * 1.6 : side === "left" ? x - GAP * 1.6 : x;
  return (
    <div className={`hv-tip hv-tip-${side}`} style={over ? { left, bottom: `calc(100% - ${y - GAP}px)` } : { left, top }} aria-hidden="true">
      {lone ? (
        <>
          <b>{lines[0].value}</b>
          <span>{head}</span>
        </>
      ) : (
        <>
          <span>{head}</span>
          <dl>
            {lines.map((l, i) => (
              <div key={i}>
                {l.color && <i style={{ background: l.color }} />}
                <dt>{l.name}</dt>
                <dd>{l.value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}
