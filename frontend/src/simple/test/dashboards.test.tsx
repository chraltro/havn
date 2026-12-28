import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AddToDashboard from "../parts/AddToDashboard";
import Tile from "../parts/Tile";
import { sixths, spans } from "../parts/TileGrid";
import Dashboard from "../pages/Dashboard";
import Dashboards from "../pages/Dashboards";
import type { Dashboard as DashboardData, DashboardList, Tile as TileData } from "../dashboards";
import { EngineerContext } from "../context";
import { serve, show, type Handler } from "./helpers";
// Recorded from a running server: the sample company, Norwegian.
import recorded from "./dashboard.json";
import { seen } from "../seen";

const plain = (s: string | null) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
const board = (over: Partial<DashboardData> = {}) => ({ ...(structuredClone(recorded.dashboard) as unknown as DashboardData), ...over });
const list = (over: Partial<DashboardList> = {}) => ({ ...(structuredClone(recorded.list) as unknown as DashboardList), ...over });
const ID = recorded.dashboard.id;
const AT = `/simple/dashboards/${ID}`;

configure({ asyncUtilTimeout: 4000 });
beforeEach(() => {
  window.scrollTo = vi.fn() as any;
});
afterEach(() => {
  cleanup();
  seen.forget();
  vi.unstubAllGlobals();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});

const answers =
  (d: DashboardData = board(), extra: Handler = () => ({ body: { id: ID, title: d.title, answers: [], contents: [] } })): Handler =>
  (at, init) => {
    if (at.startsWith(`GET ${AT}`)) return { body: d };
    if (at.startsWith("GET /simple/dashboards?")) return { body: list() };
    return extra(at, init);
  };
const titles = () => [...document.querySelectorAll(".sv-tile h2")].map((h) => h.textContent);
const names = () => [...document.querySelectorAll<HTMLInputElement>(".sv-tile-name")].map((i) => i.value);

async function open(d = board(), extra?: Handler) {
  const calls = serve(answers(d, extra));
  show(<Dashboard id={ID} />);
  await screen.findByRole("heading", { level: 1, name: d.title });
  return { calls, user: userEvent.setup() };
}
const editing = async (d = board(), extra?: Handler) => {
  const got = await open(d, extra);
  await got.user.click(screen.getByRole("button", { name: "Endre" }));
  return got;
};
const sent = (calls: { at: string; body: any }[]) => calls.filter((c) => !c.at.startsWith("GET")).map((c) => [c.at.split("?")[0], c.body]);

const last = (calls: { at: string; body: any }[]) => sent(calls).slice(-1)[0];

describe("a dashboard", () => {
  it("shows the figure, the change, the check and the age of every tile, and leads to the answer", async () => {
    await open();
    const [tile] = screen.getAllByRole("article");
    const text = plain(tile.textContent);
    expect(text).toContain("6 412 225desember 2025 til november 2026");
    expect(text).toContain("−1,7 % mot de tolv månedene før");
    expect(text).toContain("Delvis kontrollert, oppdatert");
    expect(within(tile).getByRole("link")).toHaveAttribute("href", "/simple/a/gross-margin-per-month");
  });

  it("says which tiles the period does not reach", async () => {
    await open();
    const [first, second] = screen.getAllByRole("article");
    expect(first).not.toHaveTextContent("Følger ikke perioden");
    expect(second).toHaveTextContent("Slik det står nå. Følger ikke perioden.");
  });

  it("asks the server for the period picked, and remembers it for this reader", async () => {
    const { calls, user } = await open();
    await user.click(screen.getByRole("button", { name: "I fjor" }));
    await waitFor(() => expect(calls.some((c) => c.at.includes("period=last_year"))).toBe(true));
    await user.selectOptions(screen.getByLabelText("Annen periode"), "november 2026");
    await waitFor(() => expect(calls.some((c) => c.at.includes("period=2026-11"))).toBe(true));
    cleanup();
    const again = serve(answers());
    show(<Dashboard id={ID} />);
    await screen.findByRole("heading", { level: 1 });
    expect(again[0].at).toContain("period=2026-11");
  });

  it("gives a reader without write access no way to change it", async () => {
    await open(board({ can: { change: false, ask: false, refresh: false } }));
    expect(screen.queryByRole("button", { name: "Endre" })).toBeNull();
    expect(screen.queryByLabelText("Hva vil du endre eller legge til?")).toBeNull();
    expect(screen.queryByRole("button", { name: "Oppdater tallene" })).toBeNull();
    expect(titles()).toHaveLength(4);
  });
});

describe("updating the numbers", () => {
  const refresh = { jobs: 2, running: false, done: 0, total: 0, failed: [] as string[] };

  it("starts it, says how far it has come, and says when it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let now = refresh;
      const calls = serve((at, init) => (at === `GET ${AT}/refresh` ? { body: now } : at.startsWith(`GET ${AT}`) ? { body: board({ refresh: now }) } : answers()(at, init)));
      show(<Dashboard id={ID} />);
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      now = { ...refresh, running: true, done: 1, total: 2 };
      await user.click(await screen.findByRole("button", { name: "Oppdater tallene" }));
      expect(sent(calls).map(([at]) => at)).toEqual([`POST ${AT}/refresh`]);
      expect(screen.queryByRole("button", { name: "Oppdater tallene" })).toBeNull();
      await act(() => vi.advanceTimersByTimeAsync(3100));
      expect(await screen.findByText(/1 av 2 kilder er ferdige/)).toBeInTheDocument();
      // The numbers are read again when it is done, not over and over on the way.
      expect(calls.filter((c) => c.at.startsWith(`GET ${AT}?`))).toHaveLength(1);
      now = refresh;
      await act(() => vi.advanceTimersByTimeAsync(3100));
      expect(await screen.findByText("Tallene er oppdatert.")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("names what failed, and can be tried again", async () => {
    await open(board({ refresh: { ...refresh, failed: ["Eksempelfirma"] } }));
    expect(screen.getByText(/oppdatering av Eksempelfirma ble ikke fullført/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Oppdater tallene" })).toBeInTheDocument();
  });
});

describe("the front page choice", () => {
  it("puts this one there", async () => {
    const { calls, user } = await editing(board({ front: false }));
    await user.click(screen.getByRole("button", { name: "Vis på forsiden" }));
    expect(sent(calls)).toEqual([[`PATCH ${AT}`, { front: true }]]);
    expect(screen.getByText("Står på forsiden")).toBeInTheDocument();
  });
});

describe("changing a dashboard", () => {
  it("moves a tile with the buttons, saves the order and keeps the keyboard where it was", async () => {
    const { calls, user } = await editing();
    const [a, b, c, d] = board().tiles;
    await user.click(screen.getByRole("button", { name: `Flytt ${a.title} bakover` }));
    expect(names()).toEqual([b.title, a.title, c.title, d.title]);
    expect(sent(calls)).toEqual([[`PATCH ${AT}`, { order: [b.id, a.id, c.id, d.id] }]]);
    expect(screen.getByRole("button", { name: `Flytt ${a.title} bakover` })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(`${a.title} står som nummer 2 av 4`);
    expect(screen.getByRole("button", { name: `Flytt ${b.title} fram` })).toBeDisabled();
  });

  it("offers the forms that suit the answer, and shows the new one at once", async () => {
    const { calls, user } = await editing();
    const [form] = screen.getAllByLabelText("Vis som");
    expect(within(form).getAllByRole("option").map((o) => o.textContent)).toEqual(["Tall", "Søyler", "Linje", "Tabell"]);
    await user.selectOptions(form, "Linje");
    expect(document.querySelector(".hv-line")).not.toBeNull();
    expect(sent(calls)).toEqual([[`PATCH ${AT}/tiles/${board().tiles[0].id}`, { form: "line" }]]);
  });

  it("shows an answer per year when asked, and loads its figures again", async () => {
    const d = board();
    d.tiles[0] = { ...d.tiles[0], step: "month", steps: ["month", "quarter", "year"] };
    const { calls, user } = await editing(d);
    const steps = screen.getAllByLabelText("Vis per");
    expect(steps).toHaveLength(1);
    expect(within(steps[0]).getAllByRole("option").map((o) => o.textContent)).toEqual(["Per måned", "Per kvartal", "Per år"]);
    // The other periods are read ahead, which is no answer to this change.
    const loaded = () => calls.filter((c) => c.at.startsWith(`GET ${AT}`) && !c.at.includes("period=")).length;
    const before = loaded();
    await user.selectOptions(steps[0], "Per år");
    expect(sent(calls)).toEqual([[`PATCH ${AT}/tiles/${d.tiles[0].id}`, { step: "year" }]]);
    await waitFor(() => expect(loaded()).toBe(before + 1));
  });

  it("names a year that is still running by the months it holds", () => {
    const tile = { ...board().tiles[0], in_period: false, grain: "year", mark: "2026-01-01", from: "2026-01-01", to: "2026-12-01" } as TileData;
    show(<Tile tile={tile} />);
    expect(screen.getByText("januar til november 2026")).toBeInTheDocument();
  });

  it("renames in place, and an empty name brings the answer's own back", async () => {
    const { calls, user } = await editing();
    const [name] = screen.getAllByLabelText("Navn på flisen");
    await user.clear(name);
    await user.type(name, "Margin{Enter}");
    expect(last(calls)[1]).toEqual({ title: "Margin" });
    await user.clear(name);
    await user.tab();
    await waitFor(() => expect(last(calls)[1]).toEqual({ title: "" }));
    await waitFor(() => expect(name).toHaveValue(board().tiles[0].title));
  });

  it("removes a tile, and puts it back where it stood", async () => {
    const { calls, user } = await editing();
    const [, b] = board().tiles;
    await user.click(screen.getByRole("button", { name: `Fjern ${b.title}` }));
    expect(names()).not.toContain(b.title);
    await user.click(screen.getByRole("button", { name: "Angre" }));
    await waitFor(() => expect(last(calls)).toEqual([`POST ${AT}/tiles/${b.id}/restore`, {}]));
    // It is the page as the server has it that shows it again.
    await waitFor(() => expect(names()[1]).toBe(b.title));
  });

  it("sends changes one after another, and reads the page again after the last and not before", async () => {
    const d = board();
    d.tiles[0] = { ...d.tiles[0], step: "month", steps: ["month", "quarter", "year"] };
    const [a, b] = d.tiles;
    const gates: (() => void)[] = [];
    const calls = serve(async (at, init) => {
      if (at.startsWith("PATCH")) await new Promise<void>((go) => gates.push(go));
      return at.startsWith(`GET ${AT}`) ? { body: d } : answers()(at, init);
    });
    show(<Dashboard id={ID} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Endre" }));
    const reads = () => calls.filter((c) => c.at.startsWith(`GET ${AT}`) && !c.at.includes("period=")).length;
    const before = reads();
    await user.selectOptions(screen.getAllByLabelText("Vis per")[0], "Per år");
    await user.click(screen.getByRole("button", { name: `Flytt ${a.title} bakover` }));
    expect(sent(calls)).toEqual([[`PATCH ${AT}/tiles/${a.id}`, { step: "year" }]]);
    await act(async () => gates[0]());
    await waitFor(() => expect(sent(calls)).toHaveLength(2));
    expect(reads()).toBe(before);
    expect(names().slice(0, 2)).toEqual([b.title, a.title]);
    await act(async () => gates[1]());
    await waitFor(() => expect(reads()).toBe(before + 1));
  });

  it("draws a tile from the engineer view in the form it has there", async () => {
    const drawn: TileData = {
      ...board().tiles[1], id: "w8", source: "sql", answer: null, title: "Salg", form: "chart", forms: [], trust: null, chart_type: "donut",
      config: { _visual: { columnDisplayNames: { n: "Antall" } } },
      result: { columns: ["by", "n"], rows: [["Oslo", 3], ["Bergen", 1]], truncated: false },
    };
    await editing(board({ tiles: [drawn] }));
    const tile = document.querySelector<HTMLElement>('[data-tile="w8"]')!;
    expect(tile.querySelectorAll(".hv-slice")).toHaveLength(2);
    expect(tile).toHaveTextContent("75 %");
  });

  it("asks before it removes a tile that cannot be made again here", async () => {
    const sql: TileData = {
      ...board().tiles[1], id: "w9", source: "sql", answer: null, title: "Laget for hånd", form: "table", forms: [], trust: null,
      result: { columns: ["n"], rows: [[1]], truncated: false },
    };
    const { calls, user } = await editing(board({ tiles: [...board().tiles, sql] }));
    const tile = document.querySelector<HTMLElement>('[data-tile="w9"]')!;
    expect(tile).toHaveTextContent("Ikke kontrollert. Laget i ingeniørvisningen.");
    await user.click(within(tile).getByRole("button", { name: "Fjern Laget for hånd" }));
    expect(sent(calls)).toEqual([]);
    await user.click(within(tile).getByRole("button", { name: "Fjern for godt" }));
    expect(sent(calls)).toEqual([[`DELETE ${AT}/tiles/w9`, undefined]]);
  });

  it("adds an answer that is not on it yet", async () => {
    const { calls, user } = await editing();
    await user.click((await screen.findAllByRole("button", { name: "Legg til Omsetning per måned" }))[0]);
    expect(sent(calls)[0][0]).toBe(`POST ${AT}/tiles`);
    expect(screen.queryByRole("button", { name: "Legg til Utestående per kunde" })).toBeNull();
  });

  it("stays open for the next answer after the first one on an empty dashboard", async () => {
    let filled = false;
    const full = board();
    serve((at) => {
      if (at.startsWith(`GET ${AT}`)) return { body: filled ? full : { ...full, tiles: [] } };
      if (at.startsWith("GET /simple/dashboards?")) return { body: list() };
      if (at.startsWith(`POST ${AT}/tiles`)) filled = true;
      return { body: { added: "w1" } };
    });
    show(<Dashboard id={ID} />);
    const user = userEvent.setup();
    await user.click((await screen.findAllByRole("button", { name: "Legg til Omsetning per måned" }))[0]);
    expect(await screen.findByRole("button", { name: "Ferdig" })).toBeInTheDocument();
    expect(names().length).toBe(full.tiles.length);
    await user.click(screen.getByRole("button", { name: "Ferdig" }));
    expect(screen.getByRole("button", { name: "Endre" })).toBeInTheDocument();
  });

  it("says so when a change was not saved, and shows what the server has", async () => {
    const { user } = await editing(board(), () => ({ status: 403, body: { detail: "Dashbordet er publisert." } }));
    await user.click(screen.getByRole("button", { name: `Flytt ${board().tiles[0].title} bakover` }));
    expect(await screen.findByText(/Endringen ble ikke lagret/)).toHaveTextContent("Dashbordet er publisert.");
    await waitFor(() => expect(names()[0]).toBe(board().tiles[0].title));
  });
});

describe("the way to the engineer view", () => {
  const AT_ENGINEER = `/data/dashboards/${ID}`;
  const openAs = async (engineer: boolean, d = board()) => {
    serve(answers(d));
    show(
      <EngineerContext.Provider value={engineer}>
        <Dashboard id={ID} />
      </EngineerContext.Provider>,
    );
    await screen.findByRole("heading", { level: 1, name: d.title });
    return userEvent.setup();
  };
  const links = () => screen.queryAllByRole("link").filter((a) => a.getAttribute("href")?.startsWith("/data/"));

  it("leads to the same dashboard there, ready to be changed, and to each tile's editor while changing", async () => {
    const user = await openAs(true);
    expect(links().map((a) => [a.textContent, a.getAttribute("href")])).toEqual([["Rediger i ingeniørvisningen", `${AT_ENGINEER}?edit=1`]]);
    await user.click(screen.getByRole("button", { name: "Endre" }));
    const first = board().tiles[0];
    const tile = screen.getByRole("link", { name: `Rediger ${first.title} i ingeniørvisningen` });
    expect(tile.getAttribute("href")).toBe(`${AT_ENGINEER}?widget=${first.id}`);
    expect(links()).toHaveLength(board().tiles.length + 1);
    // An ordinary link: the other view is another application, and "/" opens it from then on.
    document.addEventListener("click", (e) => e.preventDefault(), { once: true });
    await user.click(tile);
    expect(localStorage.getItem("havn_view")).toBe("engineer");
  });

  it("is in English too", async () => {
    serve(answers());
    show(
      <EngineerContext.Provider value>
        <Dashboard id={ID} />
      </EngineerContext.Provider>,
      "en",
    );
    expect(await screen.findByRole("link", { name: "Edit in the engineer view" })).toBeTruthy();
  });

  it("is not shown to an account that may not open that view, or may not change the dashboard", async () => {
    const user = await openAs(false);
    await user.click(screen.getByRole("button", { name: "Endre" }));
    expect(links()).toEqual([]);
    cleanup();
    await openAs(true, board({ can: { change: false, ask: false, refresh: false } }));
    expect(links()).toEqual([]);
  });
});

describe("one tile", () => {
  const tile = (over: Partial<TileData>) => ({ ...board().tiles[0], ...over }) as TileData;
  const text = (over: Partial<TileData>) => plain(show(<Tile tile={tile(over)} />).container.textContent);

  it("never keeps quiet about a check", () => {
    const trust = board().tiles[0].trust!;
    expect(text({ trust: { ...trust, checks: [] } })).toContain("Ikke kontrollert ennå.");
    expect(text({ trust: { ...trust, checks: [{ id: "control_x", label: "Hovedboken", status: "pass" }], stale: true } })).toContain(
      "Ikke kontrollert etter siste oppdatering.",
    );
    expect(text({ trust: { ...trust, checks: [{ id: "c", label: "Hovedboken", status: "fail", detail: "Avviker med 10,00" }] } })).toContain(
      "Hovedboken: Avviker med 10,00.",
    );
    expect(text({ trust: { ...trust, refresh: { running: false, failed: true } } })).toContain("Siste oppdatering feilet.");
    expect(text({ source: "metric", trust: null })).toContain("Ikke kontrollert.");
  });

  it("shows the first rows of a table on the front page, and says how many there are", () => {
    const rows = Array.from({ length: 20 }, (_, i) => [`Kunde ${i + 1}`, 1000 - i]);
    const owed = tile({
      form: "table", value: 2529544, of: null, picture: null, points: [],
      table: { columns: [{ name: "kunde", type: "VARCHAR", label: "Kunde" }, { name: "utestaende", type: "DOUBLE", label: "Utestående" }], rows, row_count: 20, truncated: false },
    } as Partial<TileData>);
    const wide = show(<Tile tile={owed} plain />);
    expect(wide.container.querySelectorAll("tbody tr")).toHaveLength(6);
    expect(plain(wide.container.textContent)).toContain("Viser 6 av 20 rader.");
    cleanup();
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {} }));
    const phone = show(<Tile tile={owed} plain />);
    expect(phone.container.querySelectorAll("tbody tr")).toHaveLength(3);
    expect(plain(phone.container.textContent)).toContain("Viser 3 av 20 rader.");
  });

  it("says why it has no number", () => {
    for (const [problem, words] of Object.entries({
      empty: "Ingen tall i denne perioden.",
      hidden: "Du har ikke tilgang til tallene i dette svaret.",
      failed: "Tallet kunne ikke hentes.",
      deleted: "Svaret er slettet.",
    }))
      expect(text({ problem: problem as TileData["problem"], value: null })).toContain(words);
  });

  it("writes a change in points for a share, and as an amount when a percentage says nothing", () => {
    const change = board().tiles[0].change!;
    expect(text({ unit: "%", value: 12, change: { ...change, difference: 1.5 } })).toContain("+1,5 prosentpoeng mot");
    expect(text({ change: { ...change, percent: null, previous: -5, difference: 1200 } })).toContain("+1 200 mot");
    expect(text({ change: { ...change, difference: 0, percent: 0 } })).toContain("Uendret mot");
  });

  it("says when the change is about fewer months than the figure", () => {
    const change = { ...board().tiles[0].change!, kind: "this_year" as const };
    change.now = ["2026-01-01", "2026-12-01"];
    change.then = ["2025-01-01", "2025-12-01"];
    expect(text({ from: "2026-01-01", to: "2027-01-01", change })).toContain("til og med november, mot januar til november 2025");
  });
});

describe("the grid", () => {
  it("leaves no hole at the end of a row", () => {
    expect(spans(["wide", "small", "small", "small", "wide"], 3)).toEqual([2, 1, 1, 2, 3]);
    expect(spans(["small", "wide"], 2)).toEqual([2, 2]);
    expect(spans(["small"], 3)).toEqual([3]);
    expect(spans([], 3)).toEqual([]);
  });

  it("lets two wide tiles share a row", () => {
    expect(sixths(["wide", "wide", "wide", "small", "wide"])).toEqual([3, 3, 4, 2, 6]);
    expect(sixths(["wide", "wide", "wide"])).toEqual([3, 3, 6]);
    expect(sixths(["small", "small", "small"])).toEqual([2, 2, 2]);
  });
});

describe("the list of dashboards", () => {
  it("names what each one holds, and starts an empty one", async () => {
    const calls = serve((at) => (at.startsWith("GET") ? { body: list() } : { body: { id: "new1", title: "Oversikt", answers: [], contents: [] } }));
    show(<Dashboards />);
    expect(await screen.findByRole("link", { name: /Oversikt/ })).toHaveTextContent(/og 2 til/);
    await userEvent.click(screen.getByRole("button", { name: "Start med et tomt" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/d/new1"));
    expect(sent(calls)).toEqual([["POST /simple/dashboards", { title: "Oversikt", answer: null }]]);
  });

  it("says what a dashboard is while there is none", async () => {
    serve(() => ({ body: list({ dashboards: [], answers: [] }) }));
    show(<Dashboards />);
    expect(await screen.findByRole("heading", { name: "Ingen dashbord er laget ennå." })).toBeInTheDocument();
    expect(screen.getByText(/minst ett lagret svar/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start med et tomt" })).toBeNull();
  });
});

describe("from an answer", () => {
  const card = (id: string, over = {}) => ({ id, title: `D ${id}`, updated_at: null, answers: [], contents: [], ...over });
  const press = async (over: Partial<DashboardList>) => {
    const said: any[] = [];
    const calls = serve((at) => (at.startsWith("GET") ? { body: list(over) } : { body: card("a", { title: "Penger" }) }));
    show(<AddToDashboard slug="svar" say={(x) => said.push(x)} />);
    const button = await screen.findByRole("button", { name: "Legg til på dashbord" });
    await act(() => userEvent.click(button));
    return { calls, said };
  };

  it("takes one press with no dashboard or one", async () => {
    expect(sent((await press({ dashboards: [] })).calls)).toEqual([["POST /simple/dashboards", { title: "Oversikt", answer: "svar" }]]);
    cleanup();
    const { calls, said } = await press({ dashboards: [card("a")] });
    expect(sent(calls)).toEqual([["POST /simple/dashboards/a/tiles", { answer: "svar" }]]);
    expect(said).toHaveLength(1);
  });

  it("does not put the same answer on twice", async () => {
    expect(sent((await press({ dashboards: [card("a", { answers: ["svar"] })] })).calls)).toEqual([]);
  });

  it("asks which with several, and can make a new one", async () => {
    const { calls } = await press({ dashboards: [card("a"), card("b")] });
    expect(sent(calls)).toEqual([]);
    expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["D a", "D b", "Et nytt dashbord"]);
    await userEvent.click(screen.getByRole("menuitem", { name: "D b" }));
    expect(sent(calls)).toEqual([["POST /simple/dashboards/b/tiles", { answer: "svar" }]]);
  });

  it("is not offered to someone who may only read", async () => {
    serve(() => ({ body: list({ can: { change: false, build: false } }) }));
    const { container } = show(<AddToDashboard slug="svar" say={() => {}} />);
    await act(async () => {});
    expect(container).toBeEmptyDOMElement();
  });
});
