/** What text must have against what it stands on, and what a line or a bar must have. */
export const TEXT = 4.5;
export const DRAWN = 3;

const parts = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

function light(hex: string): number {
  const [r, g, b] = parts(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [low, high] = [light(a), light(b)].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
}

/** `share` of `a` in `b`. */
export const mix = (a: string, b: string, share: number) => {
  const [x, y] = [parts(a), parts(b)];
  return `#${x.map((v, i) => Math.round(v * share + y[i] * (1 - share)).toString(16).padStart(2, "0")).join("")}`;
};

/** `color`, moved towards the text's own until it can be read on all of `on`. */
export function readable(color: string, ink: string, on: string[], least: number): string {
  for (let share = 0; share < 1; share += 0.05) {
    const got = mix(ink, color, share);
    if (on.every((x) => contrast(got, x) >= least)) return got;
  }
  return ink;
}

/** The page a number stands on, light and dark, as engine/dashboards/look.py has it. */
const PAGES = ["#ffffff", "#0c1014"];

/** A colour somebody chose for a number, as one that can be read on a light page and one that can on a dark. */
export function asText(color: string | undefined): string | undefined {
  if (!color || !/^#[0-9a-f]{6}$/i.test(color)) return color;
  return `light-dark(${readable(color, "#000000", [PAGES[0]], TEXT)}, ${readable(color, "#ffffff", [PAGES[1]], TEXT)})`;
}
