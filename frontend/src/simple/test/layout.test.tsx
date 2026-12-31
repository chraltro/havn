import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Dashboard from "../pages/Dashboard";
import { placedScreens } from "../pages/Present";
import { laidOut, type Dashboard as DashboardData } from "../dashboards";
import { flowPlaces } from "../../dashboardFlow";
import { filtersInAddress, withFilters } from "../../filterAddress";
import { seen } from "../seen";
import { serve, show, type Handler } from "./helpers";
import recorded from "./dashboard.json";

const ID = recorded.dashboard.id;
const AT = `/simple/dashboards/${ID}`;
const [A, B, C, D] = recorded.dashboard.tiles.map((x) => x.id);
const PLACES = {
  [A]: { x: 1, y: 1, w: 16, h: 6, page: "p1" },
  [B]: { x: 17, y: 1, w: 8, h: 6, page: "p1" },
  [C]: { x: 1, y: 7, w: 24, h: 6, page: "p1" },
  [D]: { x: 1, y: 1, w: 12, h: 4, page: "p2" },
};
const PAGES = [{ id: "p1", name: "Oversikt" }, { id: "p2", name: "Detaljer" }];
const board = (over: Partial<DashboardData> = {}) =>
  ({ ...(structuredClone(recorded.dashboard) as unknown as DashboardData), arranged: true, places: PLACES, pages: PAGES, ...over }) as DashboardData;

configure({ asyncUtilTimeout: 4000 });
beforeEach(() => {
  window.scrollTo = vi.fn() as any;
});
afterEach(() => {
  cleanup();
  seen.forget();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});

async function open(d = board(), extra: Handler = () => ({ body: {} })) {
  const calls = serve((at, init) => {
    if (at.startsWith(`GET ${AT}?`)) return { body: d };
    if (at.startsWith("GET /simple/dashboards?")) return { body: recorded.list };
    return extra(at, init);
  });
  show(<Dashboard id={ID} />);
  await screen.findByRole("heading", { level: 1, name: d.title });
  return { calls, user: userEvent.setup() };
}
const cell = (id: string) => document.querySelector<HTMLElement>(`[data-tile="${id}"]`);
const at = (id: string) => [cell(id)!.style.gridColumn, cell(id)!.style.gridRow];
const last = (calls: { at: string; body: any }[]) => calls.filter((c) => !c.at.startsWith("GET")).slice(-1)[0];

describe("one layout for both views", () => {
  it("stands where it was put, a page at a time", async () => {
    const { user } = await open();
    expect([at(A), at(B), at(C)]).toEqual([["1 / span 16", "1 / span 6"], ["17 / span 8", "1 / span 6"], ["1 / span 24", "7 / span 6"]]);
    expect(cell(D)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Detaljer" }));
    expect(at(D)).toEqual(["1 / span 12", "1 / span 4"]);
    expect(cell(A)).toBeNull();
  });

  it("puts the pages under each other on a narrow screen, each under its name", async () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
    await open();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent).filter((h) => PAGES.some((p) => p.name === h))).toEqual(["Oversikt", "Detaljer"]);
    expect([...document.querySelectorAll<HTMLElement>("[data-tile]")].map((el) => el.dataset.tile)).toEqual([A, B, C, D]);
    expect(at(A)).toEqual(["", ""]);
  });

  it("moves what is dragged and pushes the others down, and sends the one that was moved", async () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(24 * 40 - 12);
    const { calls, user } = await open();
    await user.click(screen.getByRole("button", { name: "Endre" }));
    const grip = cell(C)!.querySelector(".sv-grip")!;
    fireEvent.pointerDown(grip, { button: 0, isPrimary: true, clientX: 100, clientY: 500 });
    fireEvent.pointerMove(grip, { clientX: 100, clientY: 500 - 6 * 76 });
    await waitFor(() => expect([at(C)[1], at(A)[1], at(B)[1]]).toEqual(["1 / span 6", "7 / span 6", "7 / span 6"]));
    fireEvent.pointerUp(grip);
    await waitFor(() => expect(last(calls)?.body).toEqual({ move: { tile: C, x: 1, y: 1 } }));

    // By its corner, to another size.
    const corner = cell(B)!.querySelector(".sv-corner")!;
    fireEvent.pointerDown(corner, { button: 0, clientX: 900, clientY: 400 });
    fireEvent.pointerMove(corner, { clientX: 900 - 2 * 40, clientY: 400 + 76 });
    fireEvent.pointerUp(corner);
    await waitFor(() => expect(last(calls)?.body).toEqual({ w: 6, h: 7 }));
    expect(at(B)).toEqual(["17 / span 6", "7 / span 7"]);
  });

  it("names widths and heights as they are, and a width of one's own too", async () => {
    const { calls, user } = await open(board({ places: { ...PLACES, [A]: { ...PLACES[A], w: 13, h: 7 } } }));
    await user.click(screen.getByRole("button", { name: "Endre" }));
    const { title } = recorded.dashboard.tiles[0];
    await user.click(screen.getByRole("button", { name: `Tilpass ${title}` }));
    const box = screen.getByRole("region", { name: `Tilpass ${title}` });
    expect(within(box).getByLabelText("Bredde")).toHaveDisplayValue("13 av 24 kolonner");
    expect(within(box).getByLabelText("Høyde")).toHaveDisplayValue("7 rader høy");
    await user.selectOptions(within(box).getByLabelText("Bredde"), "En fjerdedel");
    await waitFor(() => expect(last(calls)?.body).toEqual({ size: "quarter" }));
    expect(at(A)[0]).toBe("1 / span 6");
    await user.selectOptions(within(box).getByLabelText("Side"), "Detaljer");
    await waitFor(() => expect(last(calls)?.body).toEqual({ move: { tile: A, page: "p2" } }));
  });

  it("says what was changed in the engineer view before it is taken back", async () => {
    const { calls, user } = await open(board({ steps: { undo: 1, redo: 0, undo_what: "Salg er flyttet" } }), () => ({ body: { ask: "Dette ble gjort i ingeniørvisningen. Angre likevel?", steps: { undo: 1, redo: 0 } } }));
    await user.click(screen.getByRole("button", { name: "Endre" }));
    await user.click(screen.getByRole("button", { name: "Angre" }));
    expect(await screen.findByText(/Dette ble gjort i ingeniørvisningen/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Angre" }));
    await waitFor(() => expect(last(calls)?.body).toEqual({ sure: true }));
  });

  it("offers an arrangement of its own as a choice that is off", async () => {
    const { calls, user } = await open();
    await user.click(screen.getByRole("button", { name: "Mer" }));
    // Only somebody who may open the engineer view has two views to tell apart.
    expect(screen.queryByRole("menuitemcheckbox")).toBeNull();
    expect(calls.every((c) => c.at.startsWith("GET"))).toBe(true);
  });
});

describe("the filters of a dashboard", () => {
  const filtered = () =>
    board({
      filters: [{ id: "f1", type: "dropdown", column: "product_group", label: "Varegruppe" }],
      saved_views: [{ id: "v1", name: "Bare mars", filters: {}, parameters: {}, clicks: [{ widget: "w", column: "month", value: "2026-03-01" }], period: null }],
    });

  it("are chosen here too, and go along to the server and in the address", async () => {
    const { calls, user } = await open(filtered(), () => ({ body: { options: ["Klær", "Verktøy"] } }));
    await screen.findByRole("option", { name: "Klær" });
    await user.selectOptions(screen.getByLabelText("Varegruppe"), "Klær");
    await waitFor(() => expect(calls.some((c) => c.at.includes("picked="))).toBe(true));
    const asked = new URLSearchParams(calls.filter((c) => c.at.includes("picked=")).slice(-1)[0].at.split("?")[1]);
    expect(JSON.parse(asked.get("picked")!).filters).toEqual({ product_group: "Klær" });
    expect(window.location.search).toContain("f_product_group=Kl");
    await user.click(screen.getByRole("button", { name: "Vis alt igjen" }));
    expect(window.location.search).toBe("");
  });

  it("holds the saved views, and what is pressed in one can be let go of", async () => {
    const { user } = await open(filtered(), () => ({ body: { options: [] } }));
    await user.selectOptions(screen.getByLabelText("Lagrede utvalg"), "Bare mars");
    await user.click(await screen.findByRole("button", { name: "Ta bort valget av Month" }));
    expect(screen.queryByRole("button", { name: "Ta bort valget av Month" })).toBeNull();
  });

  it("are the same in the address of both views", () => {
    const filters = { a: "2026", b: ["x", "y"], c: { from: "2026-01-01", to: null }, d: true };
    window.history.replaceState(null, "", withFilters("/simple/d/1?f_old=1&edit=1", filters));
    expect(window.location.search).toContain("edit=1");
    expect(filtersInAddress()).toEqual(filters);
  });
});

describe("a dashboard on a big screen", () => {
  const tile = (id: string, x: number, y: number, w: number, h: number, page = "p1") => ({ id, page, place: { x, y, w, h } }) as any;

  it("keeps what stands beside each other together, and takes a page of the dashboard at a time", () => {
    const tiles = [tile("k1", 1, 1, 12, 3), tile("k2", 13, 1, 12, 3), tile("a", 1, 4, 16, 6), tile("b", 17, 4, 8, 4), tile("c", 17, 8, 8, 2), tile("d", 1, 10, 24, 9), tile("e", 1, 1, 24, 6, "p2")];
    const got = placedScreens(tiles, PAGES);
    expect(got.map((s) => [s.name, s.rows, s.tiles.map((x) => x.tile.id)])).toEqual([
      ["Oversikt", 9, ["k1", "k2", "a", "b", "c"]],
      ["Oversikt", 9, ["d"]],
      ["Detaljer", 6, ["e"]],
    ]);
    expect(got[1].tiles[0].place.y).toBe(1);
    // One that had too little height gets more, and the numbers stay above it.
    expect(placedScreens([tiles[0], tiles[1], tile("f", 1, 4, 24, 6), tile("g", 1, 10, 24, 6)], [PAGES[0]], new Set(["f"])).map((s) => s.tiles.map((x) => x.tile.id))).toEqual([["k1", "k2", "f"], ["g"]]);
  });

  it("leaves out a row of only filters, and keeps one that stands beside a chart", () => {
    const filter = (id: string, x: number, y: number) => ({ ...tile(id, x, y, 6, 2), filter: { id, type: "dropdown", column: id } });
    const got = placedScreens([filter("f1", 1, 1), filter("f2", 7, 1), tile("a", 1, 3, 18, 6), filter("f3", 19, 3)], [PAGES[0]]);
    expect(got.map((s) => s.tiles.map((x) => x.tile.id))).toEqual([["a", "f3"]]);
    expect(got[0].tiles[0].place.y).toBe(1);
  });
});

it("reads page by page, from the top and the left", () => {
  expect(laidOut(board({ places: { ...PLACES, [A]: { ...PLACES[A], y: 20 } } })).tiles.map((x) => x.id)).toEqual([B, C, A, D]);
});

it("flows in rows that are full, each as high as the highest in it", () => {
  expect(flowPlaces(["wide", "wide", "small"], [5, 7, 4], 1280)).toEqual([
    { x: 1, y: 1, w: 24, h: 5 },
    { x: 1, y: 6, w: 16, h: 7 },
    { x: 17, y: 6, w: 8, h: 7 },
  ]);
});
