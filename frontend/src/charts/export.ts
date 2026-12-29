/*
 * A chart as a picture. The page's stylesheet and theme stay behind when the
 * drawing leaves the page, so every colour and font is written on the marks
 * themselves first.
 */
const KEPT = [
  "fill",
  "fill-opacity",
  "stroke",
  "stroke-width",
  "stroke-opacity",
  "stroke-dasharray",
  "stroke-linecap",
  "stroke-linejoin",
  "opacity",
  "paint-order",
  "font-family",
  "font-size",
  "font-weight",
  "font-variant-numeric",
  "text-anchor",
];

/** The colour a mixed or themed value comes to, as a drawing program can read it. */
function plain(value: string, pen: CanvasRenderingContext2D | null): string {
  if (!pen || !/^(color|oklab|oklch|lab|light-dark)/.test(value)) return value;
  pen.clearRect(0, 0, 1, 1);
  pen.fillStyle = value;
  pen.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
  return a === 255 ? `rgb(${r}, ${g}, ${b})` : `rgba(${r}, ${g}, ${b}, ${(a / 255).toFixed(3)})`;
}

/** The first background behind an element that is not see-through. */
function behind(el: Element | null, pen: CanvasRenderingContext2D | null): string {
  for (; el; el = el.parentElement) {
    const color = getComputedStyle(el).backgroundColor;
    if (color && color !== "transparent" && !/^rgba\(.*, 0\)$/.test(color)) return plain(color, pen);
  }
  return "#fff";
}

const NS = "http://www.w3.org/2000/svg";

/** The drawing as it looks now, with the names of its series, able to stand on its own. */
export function svgMarkup(svg: SVGSVGElement, keys: { name: string; color: string }[] = []): { text: string; width: number; height: number } {
  let pen: CanvasRenderingContext2D | null = null;
  try {
    pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  } catch {
    // No canvas: colours are kept as the browser writes them.
  }
  const width = Number(svg.getAttribute("width"));
  const height = Number(svg.getAttribute("height"));
  const copy = svg.cloneNode(true) as SVGSVGElement;
  const from = [svg, ...svg.querySelectorAll("*")];
  [copy, ...copy.querySelectorAll<SVGElement>("*")].forEach((el, i) => {
    const style = getComputedStyle(from[i]);
    const kept = KEPT.map((k) => [k, plain(style.getPropertyValue(k), pen)]).filter(([, v]) => v);
    el.removeAttribute("class");
    el.setAttribute("style", kept.map(([k, v]) => `${k}:${v}`).join(";"));
  });
  for (const name of ["tabindex", "role"]) copy.removeAttribute(name);

  // The legend is part of the page and not of the drawing, so it is written under it here.
  const ink = getComputedStyle(svg.querySelector("text") ?? svg);
  let [x, y] = [0, height + 20];
  for (const k of keys) {
    const long = k.name.length * 7 + 34;
    if (x && x + long > width) [x, y] = [0, y + 20];
    const box = document.createElementNS(NS, "rect");
    const probe = document.createElement("span");
    probe.style.color = k.color;
    svg.parentElement?.append(probe);
    const color = plain(getComputedStyle(probe).color, pen);
    probe.remove();
    for (const [a, v] of Object.entries({ x, y: y - 9, width: 10, height: 10, rx: 2, fill: color })) box.setAttribute(a, String(v));
    const name = document.createElementNS(NS, "text");
    for (const [a, v] of Object.entries({ x: x + 16, y, "font-size": 12.5, "font-family": ink.fontFamily, fill: plain(ink.fill, pen) })) name.setAttribute(a, String(v));
    name.textContent = k.name;
    copy.append(box, name);
    x += long;
  }
  const pad = 12;
  // What the numbers are stands over the drawing on the page, and goes with it.
  const over = svg.dataset.measure ? 22 : 0;
  if (over) {
    const line = document.createElementNS(NS, "text");
    for (const [a, v] of Object.entries({ x: 0, y: -8, "font-size": 12.5, "font-family": ink.fontFamily, fill: plain(ink.fill, pen) })) line.setAttribute(a, String(v));
    line.textContent = svg.dataset.measure!;
    copy.append(line);
    copy.removeAttribute("data-measure");
  }
  const size = { width: width + 2 * pad, height: (keys.length ? y + 6 : height) + 2 * pad + over };
  const page = document.createElementNS(NS, "rect");
  for (const [a, v] of Object.entries({ x: -pad, y: -pad - over, ...size, fill: behind(svg, pen) })) page.setAttribute(a, String(v));
  copy.prepend(page);
  copy.setAttribute("viewBox", `${-pad} ${-pad - over} ${size.width} ${size.height}`);
  for (const [a, v] of Object.entries(size)) copy.setAttribute(a, String(v));
  return { text: new XMLSerializer().serializeToString(copy), ...size };
}

/** The same as a PNG, at twice the size so it holds in a document. */
export function png(svg: SVGSVGElement, keys?: { name: string; color: string }[], scale = 2): Promise<Blob> {
  const { text, width, height } = svgMarkup(svg, keys);
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = width * scale;
      canvas.height = height * scale;
      canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("The picture could not be made"))));
    };
    image.onerror = () => reject(new Error("The picture could not be made"));
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(text)}`;
  });
}
