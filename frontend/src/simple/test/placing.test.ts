import { expect, test } from "vitest";
import type { Tile } from "../dashboards";
import { byPlace } from "../parts/placing";

const place = (x: number, y: number, w = 12, h = 5) => ({ x, y, w, h });
const tiles = [
  { id: "a", place: place(1, 1) }, { id: "b", place: place(13, 1) }, { id: "c", place: place(1, 6) }, { id: "d", place: place(1, 11, 6) },
] as Tile[];
// 24 columns of 50 pixels with the space between them.
const width = 1200 - 10;

function dragged(id: string, dx: number, dy: number) {
  const plan = byPlace(tiles, true, () => {});
  const now = plan.next(plan.start(document.createElement("ul")), id, { dx, dy, width } as Parameters<typeof plan.next>[2]);
  const { x, y } = (now as { at: { x: number; y: number } }).at ?? place(0, 0);
  return [x, y];
}

test("a tile that is let go a little beside the others falls into line with them", () => {
  // Meant for the right half, let go one column short of it.
  expect(dragged("c", 550, 0)).toEqual([13, 6]);
  // Its right side against the right side of another.
  expect(dragged("d", 260, 0)).toEqual([7, 11]);
});

test("a tile that is held far from every line stays where it is held", () => {
  expect(dragged("d", 480, 0)).toEqual([11, 11]);
});
