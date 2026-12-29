import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Dashboard from "../pages/Dashboard";
import Dashboards from "../pages/Dashboards";
import Home from "../pages/Home";
import Present, { screens } from "../pages/Present";
import type { Dashboard as DashboardData, DashboardList, Tile } from "../dashboards";
import { EngineerContext } from "../context";
import { serve, show, type Handler } from "./helpers";
import recorded from "./dashboard.json";
import { seen } from "../seen";

const ID = recorded.dashboard.id;
const board = (over: Partial<DashboardData> = {}) => ({ ...(structuredClone(recorded.dashboard) as unknown as DashboardData), ...over });
const list = (over: Partial<DashboardList> = {}) => ({ ...(structuredClone(recorded.list) as unknown as DashboardList), ...over });
const session = (state: string, kind = "new_question") => ({
  session: { id: "s1", kind, finished: false },
  step: { id: "step1", state, component: "choice", title: "x", props: { options: [] }, actions: [], free_text: { enabled: true } },
});
const source = { name: "demo_accounting", label: "Eksempelfirma", status: "ok", tables: ["demo_invoice"], rows: 10, last_sync_at: "2026-12-25T16:22:36+01:00" };
const card = (slug: string, title: string) => ({
  slug,
  title,
  headline: { value: 1230112, unit: null, period: "2026-11-01", grain: "month", metric: "x", previous: null, periods: [] },
  preview: { columns: [], rows: [[1]], row_count: 1, truncated: false },
  checks: [],
  status: "ok",
  updated_at: "2026-12-25T16:22:36+01:00",
});
const home = {
  workspace: { name: "Firma" },
  can_connect: true,
  can_ask: true,
  sources: [source],
  answers: [card("gross-margin-per-month", "Bruttofortjeneste per måned"), card("revenue-per-month", "Omsetning per måned")],
  open_sessions: [],
};

configure({ asyncUtilTimeout: 4000 });
beforeEach(() => {
  window.scrollTo = vi.fn() as any;
  window.innerWidth = 1920;
  window.innerHeight = 1080;
});
afterEach(() => {
  cleanup();
  seen.forget();
  vi.unstubAllGlobals();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});

const answers =
  (d = board(), l = list(), extra: Handler = () => ({ body: {} })): Handler =>
  (at, init) => {
    if (at.startsWith(`GET /simple/dashboards/${ID}`)) return { body: d };
    if (at.startsWith("GET /simple/dashboards?")) return { body: l };
    if (at.startsWith("GET /simple/home")) return { body: home };
    return extra(at, init);
  };
const heading = () => screen.findByRole("heading", { level: 1 });

describe("on a big screen", () => {
  const seven = Array.from({ length: 7 }, (_, i) => ({ ...board().tiles[0], id: `t${i}`, title: `Flis ${i}`, size: "small" }) as Tile);

  it("holds two rows at a time, and no row is short", () => {
    const got = screens(seven);
    expect(got.map((rows) => rows.map((r) => r.reduce((n, [, w]) => n + w, 0)))).toEqual([[6, 6], [6]]);
  });

  it("has the board as it was made, and half the height for a row of numbers", () => {
    const sized = (sizes: string[], form = "column") => seven.slice(0, sizes.length).map((x, i) => ({ ...x, id: `${form}${i}`, size: sizes[i], form, caveat: null }) as Tile);
    const widths = (tiles: Tile[], tight?: Set<string>) => screens(tiles, tight).map((rows) => rows.map((r) => r.map(([, w]) => w)));
    expect(widths(sized(["wide", "small", "small", "wide"]))).toEqual([[[4, 2], [2, 4]]]);
    // Two wide ones share a row, as on the page.
    expect(widths(sized(["wide", "wide"]))).toEqual([[[3, 3]]]);
    expect(widths([...sized(["small", "small", "small"], "figure"), ...sized(["wide", "small", "full"])])).toEqual([[[2, 2, 2], [4, 2], [6]]]);
    // One that showed too little there gets the height of the screen, and the rest keep their order.
    expect(widths(sized(["small", "wide", "full", "full"]), new Set(["column2"]))).toEqual([[[2, 4]], [[6]], [[6]]]);
  });

  it("goes to the next tiles and back with the keys, and leaves with Escape", async () => {
    serve(answers(board({ tiles: seven })));
    show(<Present id={ID} />);
    await heading();
    expect(screen.getAllByRole("article")).toHaveLength(6);
    // The keys work from the moment React has run its effects, which can be after the first tiles show.
    await waitFor(() => {
      fireEvent.keyDown(document.body, { key: "ArrowRight" });
      expect(screen.getAllByRole("article")).toHaveLength(1);
    });
    fireEvent.keyDown(document.body, { key: "ArrowRight" });
    expect(screen.getByRole("status")).toHaveTextContent("2 / 2");
    fireEvent.keyDown(document.body, { key: "ArrowLeft" });
    expect(screen.getAllByRole("article")).toHaveLength(6);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(window.location.pathname).toBe(`/simple/d/${ID}`);
  });

  it("turns the pages by itself when asked to, and goes on doing so the next time", async () => {
    serve(answers(board({ tiles: seven })));
    show(<Present id={ID} />);
    fireEvent.click(await screen.findByRole("button", { name: "Bla automatisk" }));
    cleanup();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      show(<Present id={ID} />);
      expect(await screen.findByRole("button", { name: "Stopp" })).toBeInTheDocument();
      expect(screen.getByRole("status")).toHaveTextContent("1 / 2");
      await act(() => vi.advanceTimersByTimeAsync(20_000));
      expect(screen.getByRole("status")).toHaveTextContent("2 / 2");
      fireEvent.change(screen.getByLabelText("Hvor lenge hver side står"), { target: { value: "5" } });
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      expect(screen.getByRole("status")).toHaveTextContent("1 / 2");
      expect(localStorage.getItem("havn_present_seconds")).toBe("5");
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps what each figure is worth in sight, and says the period once", async () => {
    serve(answers());
    show(<Present id={ID} />);
    await heading();
    const [tile] = screen.getAllByRole("article");
    expect(tile).toHaveTextContent(/Delvis kontrollert, oppdatert/);
    expect(tile).not.toHaveTextContent("desember 2025 til november 2026");
    expect(screen.getByRole("banner")).toHaveTextContent("Siste 12 måneder, desember 2025 til november 2026");
    expect(within(tile).queryByRole("link")).toBeNull();
  });

  it("switches between light and dark without touching the reader's theme", async () => {
    serve(answers());
    show(<Present id={ID} />);
    await heading();
    const page = document.querySelector<HTMLElement>(".sv-present")!;
    fireEvent.keyDown(document.body, { key: "d" });
    const first = page.style.colorScheme;
    fireEvent.keyDown(document.body, { key: "d" });
    expect([first, page.style.colorScheme].sort()).toEqual(["dark", "light"]);
    expect(document.documentElement.style.colorScheme).toBe("");
  });
});

describe("a dashboard made for you", () => {
  it("starts from the list of dashboards", async () => {
    const calls = serve(answers(board(), list(), () => ({ body: session("pick", "new_dashboard") })));
    show(<Dashboards />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Lag dashbord for meg" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/new/s1"));
    expect(calls.find((c) => c.at.startsWith("POST"))!.body).toMatchObject({ kind: "new_dashboard" });
  });

  it("is not offered to someone who may only read", async () => {
    serve(answers(board(), list({ can: { change: false, ask: false, build: false } as any })));
    show(<Dashboards />);
    await heading();
    expect(screen.queryByRole("button", { name: "Lag dashbord for meg" })).toBeNull();
  });

  it("sends a suggested question to this dashboard, and keeps it there until it has its tile", async () => {
    const calls = serve(answers(board({ suggestions: ["Hvem betaler sent?", "Hvor går lønna?"] }), list(), () => ({ body: session("pick", "new_dashboard") })));
    show(<Dashboard id={ID} />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Spør: Hvor går lønna?" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/new/s1"));
    const sent = calls.filter((c) => !c.at.startsWith("GET"));
    expect(sent.map((c) => [c.at.split(" ")[0], c.body])).toMatchObject([
      ["POST", { kind: "new_dashboard", dashboard: ID }],
      ["POST", { action: "continue", text: "Hvor går lønna?" }],
    ]);
  });

  it("takes what to change in the reader's own words", async () => {
    const calls = serve(answers(board(), list(), () => ({ body: session("proposing", "new_dashboard") })));
    show(<Dashboard id={ID} />);
    const user = userEvent.setup();
    const field = await screen.findByLabelText("Hva vil du endre eller legge til?");
    await user.click(screen.getByRole("button", { name: "Vis hva som blir endret" }));
    expect(field).toHaveFocus();
    await user.type(field, "vis marginen som linje{Enter}");
    await waitFor(() => expect(window.location.pathname).toBe("/simple/new/s1"));
    expect(calls.filter((c) => !c.at.startsWith("GET")).map((c) => c.body)).toMatchObject([
      { kind: "new_dashboard", dashboard: ID },
      { action: "continue", text: "vis marginen som linje" },
    ]);
  });
});

describe("the front page", () => {
  it("shows the first dashboard, and leads to it", async () => {
    serve(answers());
    show(<Home />);
    expect(await screen.findByRole("link", { name: recorded.dashboard.title })).toHaveAttribute("href", `/simple/d/${ID}`);
    expect(screen.getAllByRole("article")).toHaveLength(recorded.dashboard.tiles.length);
    // The answers that are not on it are listed below, with what they are worth.
    const others = within(screen.getByRole("heading", { name: "Lagrede svar" }).closest("section")!);
    expect(others.getAllByRole("listitem")).toHaveLength(1);
    expect(others.getByRole("listitem")).toHaveTextContent(/Omsetning per måned.*230.*kontrollert/i);
  });

  it("lists five of many saved answers, and never leaves out one that did not pass", async () => {
    const many = Array.from({ length: 9 }, (_, i) => ({ ...card(`s${i}`, `Svar ${i}`), checks: [{ id: "x", label: "x", status: i === 7 ? "fail" : "pass" }], status: i === 7 ? "failed" : "ok" }));
    serve((at, init) => (at.startsWith("GET /simple/home") ? { body: { ...home, answers: many } } : answers()(at, init)));
    show(<Home />);
    const others = within((await screen.findByRole("heading", { name: "Lagrede svar" })).closest("section")!);
    const listed = () => others.getAllByRole("listitem").map((x) => within(x).getByRole("link").textContent);
    await waitFor(() => expect(listed()).toEqual(["Svar 0", "Svar 1", "Svar 2", "Svar 3", "Svar 4", "Svar 7"]));
    await userEvent.click(others.getByRole("button", { name: "Vis 3 til" }));
    expect(listed()).toHaveLength(9);
    await userEvent.click(others.getByRole("button", { name: "Vis færre" }));
    expect(listed()).toHaveLength(6);
  });

  it("says once that the figures are checked, and on a tile only what is not as it should be", async () => {
    serve(answers());
    show(<Home />);
    await screen.findByRole("link", { name: recorded.dashboard.title });
    const tiles = screen.getAllByRole("article");
    const once = screen.getByText(/tallene her er kontrollert, oppdatert/);
    expect(once.closest("article")).toBeNull();
    expect(tiles.filter((x) => /Kontrollert, oppdatert/.test(x.textContent ?? ""))).toHaveLength(0);
    // What a tile still says about itself is under its figure, not over it.
    for (const note of screen.queryAllByText(/perioden/).filter((x) => x.closest("article")))
      expect(note.closest(".sv-tile-foot")).not.toBeNull();
  });

  it("leads to the dashboard in the engineer view for those who may open it and change the dashboard", async () => {
    const can = { change: true, ask: true, refresh: true };
    serve(answers(board({ can })));
    const { unmount } = show(
      <EngineerContext.Provider value={true}>
        <Home />
      </EngineerContext.Provider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    expect(screen.getByRole("link", { name: `Rediger ${recorded.dashboard.title} i ingeniørvisningen` })).toHaveAttribute(
      "href",
      `/data/dashboards/${ID}?edit=1`,
    );
    unmount();

    // Locked to the simple view, or without the right to change the dashboard: no link.
    seen.forget();
    serve(answers(board({ can })));
    const locked = show(<Home />);
    await screen.findByRole("link", { name: recorded.dashboard.title });
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    expect(screen.queryByRole("link", { name: `Rediger ${recorded.dashboard.title} i ingeniørvisningen` })).toBeNull();
    locked.unmount();

    seen.forget();
    serve(answers(board({ can: { ...can, change: false } })));
    show(
      <EngineerContext.Provider value={true}>
        <Home />
      </EngineerContext.Provider>,
    );
    await screen.findByRole("link", { name: recorded.dashboard.title });
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    expect(screen.queryByRole("link", { name: `Rediger ${recorded.dashboard.title} i ingeniørvisningen` })).toBeNull();
  });

  it("has the period of the dashboard's own page", async () => {
    const calls = serve(answers());
    show(<Home />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "I fjor" }));
    await waitFor(() => expect(calls.some((c) => c.at.includes(`/dashboards/${ID}?period=last_year`))).toBe(true));
    expect(localStorage.getItem(`havn_simple_period_${ID}`)).toBe("last_year");
  });

  it("says nothing beside the period, and has the way back in the list", async () => {
    const own = board({ own_periods: true });
    own.tiles = own.tiles.map((x) => ({ ...x, in_period: false }));
    localStorage.setItem(`havn_simple_period_${ID}`, "all");
    serve(answers({ ...own, period: { ...own.period, id: "all" } }));
    show(<Home />);
    const list = await screen.findByRole("combobox", { name: "Annen periode" });
    expect(screen.queryByText(/Ditt valg/)).toBeNull();
    await userEvent.selectOptions(list, "Perioden hvert svar har");
    await waitFor(() => expect(localStorage.getItem(`havn_simple_period_${ID}`)).toBeFalsy());
  });

  it("offers to make another, and asks also when only an engineer's tables are there", async () => {
    serve((at: string, init: RequestInit) => {
      const got = answers(board(), list({ can: { change: true, ask: true, build: true } as any }))(at, init);
      return at.startsWith("GET /simple/home") ? { body: { ...(got as any).body, sources: [], answers: [], has_data: true } } : got;
    });
    show(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    expect(screen.getByRole("button", { name: "Lag dashbord for meg" })).toBeInTheDocument();
    expect(screen.getByLabelText("Hva vil du vite?")).toBeInTheDocument();
  });

  it("offers to make one while there is none", async () => {
    serve(answers(board(), list({ dashboards: [], front: null, can: { change: true, ask: true, build: true } as any })));
    show(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    expect(screen.getByRole("button", { name: "Lag dashbord for meg" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Bruttofortjeneste per måned/ })).toBeInTheDocument();
  });
});
