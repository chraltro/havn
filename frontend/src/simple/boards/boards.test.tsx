import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { OnPageContext } from "../../charts/onPage";
import type { Point } from "../../charts/TimeChart";
import type { Size } from "../../dashboardFlow";
import type { Tile } from "../dashboards";
import { fixtures, serve, show } from "../test/helpers";
import recorded from "../test/dashboard.json";
import { Months, NameRows, roomFor, shortened } from "./Bars";
import { drawsMonths } from "./draws";
import { mosaic } from "./mosaic";
import { before, tones } from "./tones";

const ID = recorded.dashboard.id;
const OTHER = "b0000000-0000-4000-8000-000000000002";

describe("how large each field is", () => {
  const sum = (cells: { w: number; h: number }[]) => cells.reduce((n, c) => n + c.w * c.h, 0);

  it("leaves no hole, however many there are and however wide the page is", () => {
    const sizes: Size[] = ["small", "wide", "small", "full", "small", "wide", "wide", "small", "small"];
    for (const columns of [1, 2, 3, 4]) {
      for (let n = 1; n <= sizes.length; n++) {
        const cells = mosaic(sizes.slice(0, n), columns);
        expect(cells).toHaveLength(n);
        expect(cells.every((c) => c.w >= 1 && c.w <= columns)).toBe(true);
        expect(sum(cells) % columns).toBe(0);
      }
    }
  });

  it("gives the first number the most room, with words over it as wide as the page", () => {
    expect(mosaic(["small", "small", "small"], 3)).toEqual([{ w: 2, h: 2 }, { w: 1, h: 1 }, { w: 1, h: 1 }]);
    expect(mosaic(["small", "small", "small"], 3, 1)).toEqual([{ w: 3, h: 1 }, { w: 2, h: 2 }, { w: 1, h: 2 }]);
  });
});

describe("the numbers on the bars", () => {
  const write = (v: number, size: number, digits: number) => (v / size).toFixed(digits);
  const year = (v: number): Point[] => Array.from({ length: 12 }, (_, i) => [`2026-${String(i + 1).padStart(2, "0")}-01`, v]);

  it("are in thousands or millions when they would be too long", () => {
    expect(shortened([900, 1200])).toEqual({ size: 1, digits: 0 });
    expect(shortened([900, -12_000])).toEqual({ size: 1000, digits: 0 });
    expect(shortened([12_000_000])).toEqual({ size: 1_000_000, digits: 1 });
    expect(shortened([4.5, 12], "%")).toEqual({ size: 1, digits: 0 });
    expect(shortened([2.5, null])).toEqual({ size: 1, digits: 1 });
  });

  it("are written shorter before a month is left out", () => {
    const got = roomFor(year(1_250_000), 340, 12, "kr", write);
    expect(got.shown).toHaveLength(12);
    expect(got.size).toBe(1_000_000);
    expect(roomFor(year(1_250_000), 800, 12, "kr", write).size).toBe(1000);
    expect(roomFor(year(1_250_000), 120, 12, "kr", write).shown.length).toBeLessThan(12);
  });

  it("are only for a chart nobody has chosen another way for", () => {
    const of = { form: "column", grain: "month", points: year(1) };
    expect(drawsMonths(of)).toBe(true);
    expect(drawsMonths({ ...of, grain: "day" })).toBe(false);
    expect(drawsMonths({ ...of, look: { stacked: true } as never })).toBe(false);
    expect(drawsMonths({ ...of, points: [] })).toBe(false);
  });
});

describe("what the page was asked to show only", () => {
  const on = (pressed: string[], ui: ReactElement) => show(<OnPageContext.Provider value={{ pressed, picked: pressed.length > 0, order: { current: null } }}>{ui}</OnPageContext.Provider>);
  const lit = () => [...document.querySelectorAll("li[data-on]")].map((x) => x.textContent);
  const points: Point[] = [["2026-01-01", 10], ["2026-02-01", 20], ["2026-03-01", 30]];
  afterEach(cleanup);

  it("stands out among the months and among the names", () => {
    on(["2026-02-01"], <Months points={points} grain="month" name="Salg" say={String} />);
    expect(lit()).toEqual([expect.stringContaining("20")]);
    cleanup();
    on(["Bergen"], <NameRows rows={[["Oslo", 3], ["Bergen", 2]]} name="Salg" />);
    expect(lit()).toEqual([expect.stringContaining("Bergen")]);
  });

  it("is nothing until something is pressed", () => {
    on([], <NameRows rows={[["Oslo", 3], ["Bergen", 2]]} name="Salg" />);
    expect(lit()).toEqual([]);
  });
});

describe("the ground of each field", () => {
  const tile = (over: object) => ({ form: "figure", value: 1, ...over }) as unknown as Tile;

  it("is dark for the first that holds numbers, and somebody's own where one is chosen", () => {
    const tiles = [tile({ form: "text" }), tile({}), tile({}), tile({ form: "table", value: null }), tile({ background: "#ffeecc" })];
    expect(tones(tiles, false)).toEqual(["hb-words", "hb-first hb-deep", "hb-pale", "hb-white", ""]);
    expect(tones(tiles, true)).toEqual(["", "hb-first", "", "", ""]);
    expect(before(tiles)).toBe(1);
  });
});

describe("the boards", () => {
  beforeEach(() => {
    window.scrollTo = vi.fn() as never;
    vi.resetModules();
    localStorage.setItem("havn_simple_shape", "boards");
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  const list = { ...recorded.list, front: null as string | null, dashboards: [{ id: ID, title: "Oversikt", updated_at: null, answers: [], contents: [] }, { id: OTHER, title: "Lager", updated_at: null, answers: [], contents: [] }] };

  async function visit(path: string, over: { home?: object; list?: object } = {}) {
    window.history.replaceState(null, "", path);
    const calls = serve((at) => {
      if (at === "GET /simple/config") return { body: { enabled: true, default_view: "simple", locale: "nb" } };
      if (at === "GET /auth/status") return { body: { auth_enabled: false, needs_setup: false } };
      if (at.startsWith("GET /simple/home")) return { body: { ...structuredClone(fixtures.home), ...over.home } };
      if (at.startsWith("GET /simple/dashboards?")) return { body: { ...list, ...over.list } };
      if (at.startsWith("GET /simple/dashboards/")) return { body: { ...structuredClone(recorded.dashboard), id: at.includes(OTHER) ? OTHER : ID, title: at.includes(OTHER) ? "Lager" : "Oversikt" } };
      return { status: 404, body: {} };
    });
    const { default: SimpleApp } = await import("../SimpleApp");
    const { AuthProvider: Auth } = await import("../../AuthContext");
    render(
      <Auth>
        <SimpleApp />
      </Auth>,
    );
    return { calls, user: userEvent.setup() };
  }
  // One at the top for a wide screen and one at the foot for a phone: the stylesheet shows one of them.
  const button = async (name: string) => (await screen.findAllByRole("button", { name }))[0];
  const names = () => within(screen.getByRole("navigation", { name: "Dashbordene" })).getAllByRole("link");
  const fields = () => document.querySelectorAll(".hb-panel[data-on] .hb-fields > li").length;

  it("puts the first dashboard on the front page when nobody has chosen, and goes to the next", async () => {
    const { user } = await visit("/simple");
    await waitFor(() => expect(fields()).toBe(recorded.dashboard.tiles.length));
    expect(names().map((x) => x.textContent)).toEqual(["Oversikt", "Lager"]);
    await user.click(names()[1]);
    await waitFor(() => expect(window.location.pathname).toBe(`/simple/d/${OTHER}`));
    expect(names()[1]).toHaveAttribute("aria-current", "page");
    await user.click(names()[0]);
    await waitFor(() => expect(window.location.pathname).toBe("/simple"));
  });

  it("has every page in the menu", async () => {
    const { user } = await visit("/simple", { home: { sources: [{ id: "shop", name: "Shop" }], can_connect: true } });
    await waitFor(() => expect(fields()).toBeGreaterThan(0));
    await user.click(await button("Meny"));
    const menu = within(await screen.findByRole("dialog", { name: "Meny" }));
    // What is seldom used is behind one line, and that says what is there.
    await user.click(menu.getByRole("button", { name: /Mer i havn/ }));
    const to = menu.getAllByRole("link").map((x) => x.getAttribute("href"));
    for (const page of ["", "/d", `/d/${OTHER}`, "/answers", "/reports", "/notes", "/rules", "/sources", "/settings", "/figure", "/matching", "/cash", "/exports"]) expect(to).toContain(`/simple${page}`);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("asks from every page", async () => {
    const { user } = await visit("/simple/answers");
    await user.click(await button("Spør om tallene"));
    expect(await screen.findByRole("textbox")).toHaveFocus();
  });

  it("has one field to ask in: what to change on a board is written once it is being changed", async () => {
    const { user } = await visit("/simple");
    await waitFor(() => expect(fields()).toBeGreaterThan(0));
    expect(screen.queryByRole("textbox")).toBeNull();
    await user.click((await screen.findAllByRole("button", { name: "Endre" }))[0]);
    expect(await screen.findByLabelText("Hva vil du endre eller legge til?")).toBeInTheDocument();
  });

  it("opens a field over the page, and Escape puts it back", async () => {
    const { user } = await visit("/simple");
    await waitFor(() => expect(fields()).toBeGreaterThan(0));
    await user.click(document.querySelector<HTMLElement>(".hb-panel[data-on] .hb-deep h2")!);
    await waitFor(() => expect(document.querySelector(".hb-grown")).toContainElement(document.activeElement as HTMLElement));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(document.querySelector(".hb-grown")).toBeNull());
    expect(window.location.pathname).toBe("/simple");
  });

  it("gives the look from before back with one press, and the new one again", async () => {
    const { user } = await visit("/simple");
    await user.click(await button("Meny"));
    await user.click(await screen.findByRole("button", { name: "Forrige utseende" }));
    await waitFor(() => expect(document.querySelector(".hb")).toBeNull());
    expect(localStorage.getItem("havn_simple_shape")).toBe("before");
    await user.click(await screen.findByRole("button", { name: "Meny" }));
    await user.click(await screen.findByRole("menuitem", { name: "Bytt til det nye utseendet" }));
    await waitFor(() => expect(document.querySelector(".hb")).not.toBeNull());
  });

  it("does not take the numbers of a board nobody has looked at for seen", async () => {
    const { calls } = await visit("/simple");
    await waitFor(() => expect(calls.some((c) => c.at.includes(OTHER))).toBe(true), { timeout: 5000 });
    await waitFor(() => expect(document.querySelectorAll(".hb-panel .hb-fields").length).toBe(2));
    await new Promise((done) => setTimeout(done, 600));
    expect(calls.filter((c) => c.at.startsWith("GET /simple/moved"))).toHaveLength(1);
  });
});
