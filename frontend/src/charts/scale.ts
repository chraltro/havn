export interface Scale {
  min: number;
  max: number;
  step: number;
  ticks: number[];
  /** Each step is ten times the one before. */
  log?: boolean;
}

/** An axis where the same distance is the same number of times larger. Between two powers of ten there are marks at 2 and 5. */
export function logScale(min: number, max: number): Scale {
  const [low, high] = [Math.floor(Math.log10(min) + 1e-9), Math.max(Math.floor(Math.log10(min) + 1e-9) + 1, Math.ceil(Math.log10(max) - 1e-9))];
  const between = high - low < 3 ? [1, 2, 5] : [1];
  const ticks = Array.from({ length: high - low }, (_, i) => between.map((m) => Number((m * 10 ** (low + i)).toPrecision(12)))).flat();
  return { min: 10 ** low, max: 10 ** high, step: 10 ** low, ticks: [...ticks, Number((10 ** high).toPrecision(12))], log: true };
}

/** An axis from `min` to `max` in steps of 1, 2 or 5 times a power of ten. */
export function niceScale(min: number, max: number, wanted = 5): Scale {
  if (!Number.isFinite(min) || !Number.isFinite(max)) [min, max] = [0, 1];
  if (min === max) {
    if (min === 0) max = 1;
    else [min, max] = min > 0 ? [0, max] : [min, 0];
  }
  const rough = (max - min) / wanted;
  const size = 10 ** Math.floor(Math.log10(rough));
  const share = rough / size;
  const step = size * (share <= 1.5 ? 1 : share <= 3 ? 2 : share <= 7 ? 5 : 10);
  const from = Math.floor(min / step + 1e-9) * step;
  const to = Math.ceil(max / step - 1e-9) * step;
  const count = Math.round((to - from) / step);
  // Counted, not added up: 0.1 + 0.2 is not a tick.
  const ticks = Array.from({ length: count + 1 }, (_, i) => Number((from + i * step).toPrecision(12)) + 0);
  return { min: ticks[0], max: ticks[count], step, ticks };
}

/** The axis for numbers drawn from a baseline, which has to show zero. */
export function zeroScale(values: number[], wanted?: number): Scale {
  let min = 0;
  let max = 0;
  for (const v of values) {
    if (v < min) min = v;
    if (v > max) max = v;
  }
  return niceScale(min, max, wanted);
}
