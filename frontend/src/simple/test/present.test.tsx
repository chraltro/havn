import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Dashboard from "../pages/Dashboard";
import Dashboards from "../pages/Dashboards";
import Home from "../pages/Home";
import Present, { screens } from "../pages/Present";
import type { Dashboard as DashboardData, DashboardList, Tile } from "../dashboards";
import { serve, show, type Handler } from "./helpers";
import recorded from "./dashboard.json";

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
    expect(got.map((rows) => rows.map((r) => r.reduce((n, [, w]) => n + w, 0)))).toEqual([[3, 3], [3]]);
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

  it("keeps what each figure is worth in sight, and says the period once", async () => {
    serve(answers());
    show(<Present id={ID} />);
    await heading();
    const [tile] = screen.getAllByRole("article");
    expect(tile).toHaveTextContent(/Kontrollert, oppdatert/);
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

  it("turns a suggested question into a question, with the words filled in", async () => {
    const calls = serve(answers(board({ suggestions: ["Hvem betaler sent?", "Hvor går lønna?"] }), list(), () => ({ body: session("goal") })));
    show(<Dashboard id={ID} />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Spør: Hvor går lønna?" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/new/s1"));
    const sent = calls.filter((c) => !c.at.startsWith("GET"));
    expect(sent.map((c) => [c.at.split(" ")[0], c.body])).toMatchObject([
      ["PATCH", { drop_suggestion: 1 }],
      ["POST", { kind: "new_question" }],
    ]);
    const { useDraft } = await import("../steps/drafts");
    const Probe = () => <p>{useDraft("step1", "text", "")[0]}</p>;
    show(<Probe />);
    expect(screen.getByText("Hvor går lønna?", { selector: "p" })).toBeInTheDocument();
  });
});

describe("the front page", () => {
  it("shows the first dashboard, and leads to it", async () => {
    serve(answers());
    show(<Home />);
    expect(await screen.findByRole("link", { name: recorded.dashboard.title })).toHaveAttribute("href", `/simple/d/${ID}`);
    expect(screen.getAllByRole("article")).toHaveLength(recorded.dashboard.tiles.length);
    // The answers that are not on it are listed below, with what they are worth.
    const others = within(screen.getByRole("heading", { name: "Andre svar" }).closest("section")!);
    expect(others.getAllByRole("listitem")).toHaveLength(1);
    expect(others.getByRole("listitem")).toHaveTextContent(/Omsetning per måned.*230.*kontrollert/i);
  });

  it("offers to make one while there is none", async () => {
    serve(answers(board(), list({ dashboards: [], front: null, can: { change: true, ask: true, build: true } as any })));
    show(<Home />);
    expect(await screen.findByRole("button", { name: "Lag dashbord for meg" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Bruttofortjeneste per måned/ })).toBeInTheDocument();
  });
});
