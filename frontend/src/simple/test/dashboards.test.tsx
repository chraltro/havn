import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AddToDashboard from "../parts/AddToDashboard";
import PageChecked from "../parts/PageChecked";
import Tile from "../parts/Tile";
import { datesOf } from "../../chosenPeriod";
import { contrast } from "../../charts/contrast";
import { THEMES, coloursOn } from "../themes";
import { sixths, spans, twelfths } from "../../dashboardFlow";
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
  await screen.findByRole("button", { name: "Skriv en tekst" });
  return got;
};
/** The tools of a tile, which come up when it is pressed. */
const tools = async (user: ReturnType<typeof userEvent.setup>, title: string) => {
  const button = screen.getByRole("button", { name: `Tilpass ${title}` });
  if (button.getAttribute("aria-expanded") === "false") await user.click(button);
  return screen.getByRole("region", { name: `Tilpass ${title}` });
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

  it("says it in the line beside the figure when that line has the time, and not at all when the title does", async () => {
    const d = board();
    const own = { ...d.tiles[0], in_period: false, fixed: false, as_of: "2026-10-31", about: null, from: null, to: null };
    d.tiles = [{ ...own, title: "Utestående" }, { ...own, id: "named", title: "Utestående 31. oktober 2026" }] as typeof d.tiles;
    await open(d);
    const [plainly, named] = screen.getAllByRole("article");
    expect(within(plainly).getByText(/per 31\. okt\. 2026, uansett periode/)).toBeInTheDocument();
    expect(plainly).not.toHaveTextContent("Følger ikke perioden");
    expect(named).not.toHaveTextContent(/uansett periode|Følger ikke perioden/);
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
      await user.click(await screen.findByRole("button", { name: "Mer" }));
      await user.click(screen.getByRole("menuitem", { name: "Oppdater tallene" }));
      expect(sent(calls).map(([at]) => at)).toEqual([`POST ${AT}/refresh`]);
      await user.click(screen.getByRole("button", { name: "Mer" }));
      expect(screen.getByRole("menuitem", { name: "Oppdater tallene" }), "not twice at once").toBeDisabled();
      await act(() => vi.advanceTimersByTimeAsync(3100));
      expect(await screen.findByText(/1 av 2 kilder er ferdige/)).toBeInTheDocument();
      // The numbers are read again when it is done, not over and over on the way.
      expect(calls.filter((c) => c.at.startsWith(`GET ${AT}?`))).toHaveLength(1);
      now = refresh;
      await act(() => vi.advanceTimersByTimeAsync(3100));
      expect(await screen.findByText(/^Tallene er oppdatert\./)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("names what failed, and can be tried again", async () => {
    const { calls, user } = await open(board({ refresh: { ...refresh, failed: ["Eksempelfirma"] } }));
    expect(screen.getByText(/oppdatering av Eksempelfirma ble ikke fullført/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Prøv igjen" }));
    expect(sent(calls).map(([at]) => at)).toEqual([`POST ${AT}/refresh`]);
  });
});

describe("the front page choice", () => {
  it("puts this one there", async () => {
    const { calls, user } = await editing(board({ front: false }));
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Legg på forsiden" }));
    expect(sent(calls)).toEqual([[`PUT ${AT}/front`, { on: true }]]);
    expect(await screen.findByText("Lagt på forsiden din.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Ta bort fra forsiden" }));
    expect(sent(calls)[1]).toEqual([`PUT ${AT}/front`, { on: false }]);
  });
});

describe("changing a dashboard", () => {
  it("moves a tile with the buttons, saves the order and keeps the keyboard where it was", async () => {
    const { calls, user } = await editing();
    const [a, b, c, d] = board().tiles;
    await tools(user, a.title);
    await user.click(screen.getByRole("button", { name: `Flytt ${a.title} bakover` }));
    expect(names()).toEqual([b.title, a.title, c.title, d.title]);
    // The first move arranges the page: the others are told to stay where the screen has them.
    const [[at, body]] = sent(calls);
    expect([at, body.move]).toEqual([`PATCH ${AT}`, { tile: a.id, to: 1 }]);
    expect(Object.keys(body.shown).sort()).toEqual([a, b, c, d].map((x) => x.id).sort());
    expect(screen.getByRole("button", { name: `Flytt ${a.title} bakover` })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(`${a.title} står som nummer 2 av 4`);
    expect(within(await tools(user, b.title)).getByRole("button", { name: `Flytt ${b.title} fram` })).toBeDisabled();
    expect(screen.queryByRole("region", { name: `Tilpass ${a.title}` })).toBeNull();
  });

  it("closes what was opened for a tile with Escape, with the keyboard on the button still, and not from a name", async () => {
    const { user } = await editing();
    const [a] = board().tiles;
    await tools(user, a.title);
    await user.click(screen.getAllByRole("textbox").find((i) => (i as HTMLInputElement).value === a.title)!);
    await user.keyboard("{Escape}");
    expect(screen.getByRole("region", { name: `Tilpass ${a.title}` })).toBeInTheDocument();
    screen.getByRole("button", { name: `Tilpass ${a.title}` }).focus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: `Tilpass ${a.title}` })).toBeNull();
  });

  it("offers thousands for amounts, and not for a number of days", async () => {
    const d = board();
    d.tiles[0] = { ...d.tiles[0], unit: "dager", table: null } as never;
    d.tiles[1] = { ...d.tiles[1], unit: "kr" };
    const { user } = await editing(d);
    expect(within(await tools(user, d.tiles[0].title)).queryByText("Beløp")).toBeNull();
    expect(within(await tools(user, d.tiles[1].title)).getByText("Beløp")).toBeInTheDocument();
  });

  /** The tiles under each other, 100 high each, in the order their styles give them. */
  const underEachOther = () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("1000px"), addEventListener() {}, removeEventListener() {} }));
    const place = (el: HTMLElement) => {
      const all = [...(el.parentElement?.children ?? [])] as HTMLElement[];
      return el.style.order ? Number(el.style.order) : all.indexOf(el);
    };
    vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
      return this.dataset.tile ? place(this) * 100 : 0;
    });
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(100);
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(400);
  };
  const at = (id: string) => document.querySelector<HTMLElement>(`[data-tile="${id}"]`)!;

  it.each([
    ["back", 2, 0],
    ["on", 0, 2],
  ])("moves a dragged tile %s to the place it is over, and the others make room while it is held", async (_, from, to) => {
    underEachOther();
    const { calls } = await editing();
    const ids = board().tiles.map((x) => x.id);
    const moved = ids[from];
    const grip = at(moved).querySelector(".sv-grip")!;
    fireEvent.pointerDown(grip, { button: 0, isPrimary: true, clientX: 10, clientY: from * 100 + 50 });
    fireEvent.pointerMove(grip, { clientX: 10, clientY: to * 100 + 50 });
    const order = ids.filter((id) => id !== moved);
    order.splice(to, 0, moved);
    await waitFor(() => expect([...ids].sort((a, b) => Number(at(a).style.order) - Number(at(b).style.order))).toEqual(order));
    expect(sent(calls)).toEqual([]);
    fireEvent.pointerUp(grip);
    await waitFor(() => expect(sent(calls)).toEqual([[`PATCH ${AT}`, { order }]]));
  });

  it("lets go of what is dragged with Escape, and nothing is saved", async () => {
    underEachOther();
    const { calls } = await editing();
    const { id } = board().tiles[2];
    const grip = at(id).querySelector(".sv-grip")!;
    fireEvent.pointerDown(grip, { button: 0, isPrimary: true, clientX: 10, clientY: 250 });
    fireEvent.pointerMove(grip, { clientX: 10, clientY: 50 });
    await waitFor(() => expect(at(id).style.order).not.toBe(""));
    fireEvent.keyDown(document.body, { key: "Escape" });
    fireEvent.pointerUp(grip);
    expect(at(id).style.order).toBe("");
    expect(sent(calls)).toEqual([]);
  });

  it("offers to change or take off a tile that is held, and not one that is only pressed", async () => {
    const calls = serve(answers(board()));
    show(<Dashboard id={ID} />);
    const { id, title } = board().tiles[0];
    await waitFor(() => expect(at(id)).not.toBeNull());
    fireEvent.pointerDown(at(id), { button: 0, isPrimary: true, clientX: 10, clientY: 50 });
    fireEvent.pointerUp(at(id));
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.pointerDown(at(id), { button: 0, isPrimary: true, clientX: 10, clientY: 50 });
    const menu = await screen.findByRole("menu", { name: title });
    fireEvent.pointerUp(at(id));
    expect(within(menu).getAllByRole("menuitem").map((x) => x.textContent)).toEqual(["Endre", "Fjern fra dashbordet"]);
    // The press that held it is over a moment after the finger is gone.
    await new Promise((over) => setTimeout(over, 120));
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Fjern fra dashbordet" }));
    await waitFor(() => expect(sent(calls)).toHaveLength(1));
    expect(sent(calls)[0][0]).toBe(`DELETE ${AT}/tiles/${id}`);
  });

  it("offers the forms that suit the answer, and shows the new one at once", async () => {
    const { calls, user } = await editing();
    expect(screen.queryByLabelText("Vis som")).toBeNull();
    await tools(user, board().tiles[0].title);
    const form = screen.getByLabelText("Vis som");
    expect(within(form).getAllByRole("option").map((o) => o.textContent)).toEqual(["Tall", "Søyler", "Linje", "Tabell"]);
    await user.selectOptions(form, "Linje");
    expect(document.querySelector(".hv-line")).not.toBeNull();
    expect(sent(calls)).toEqual([[`PATCH ${AT}/tiles/${board().tiles[0].id}`, { form: "line" }]]);
  });

  it("shows an answer per year when asked, and loads its figures again", async () => {
    const d = board();
    d.tiles[0] = { ...d.tiles[0], step: "month", steps: ["month", "quarter", "year"] };
    const { calls, user } = await editing(d);
    await tools(user, d.tiles[0].title);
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
    expect(screen.getByText("januar til november 2026, uansett periode")).toBeInTheDocument();
  });

  it("renames in place, and an empty name brings the answer's own back", async () => {
    const { calls, user } = await editing();
    const [name] = screen.getAllByLabelText("Navn på kortet");
    await user.clear(name);
    await user.type(name, "Margin{Enter}");
    expect(last(calls)[1]).toEqual({ title: "Margin" });
    await user.clear(name);
    await user.tab();
    await waitFor(() => expect(last(calls)[1]).toEqual({ title: "" }));
    await waitFor(() => expect(name).toHaveValue(board().tiles[0].title));
  });

  it("removes a tile, and puts it back where it stood", async () => {
    const { calls, user } = await editing(board(), (at) => ({ body: { id: ID, title: "", answers: [], contents: [], steps: { undo: at.includes("undo") ? 0 : 1, redo: 0 } } }));
    const [, b] = board().tiles;
    expect(screen.queryByRole("button", { name: "Angre" })).toBeNull();
    await tools(user, b.title);
    await user.click(screen.getByRole("button", { name: `Fjern ${b.title}` }));
    expect(names()).not.toContain(b.title);
    await user.click(await screen.findByRole("button", { name: "Angre" }));
    await waitFor(() => expect(last(calls)).toEqual([`POST ${AT}/undo`, { sure: false }]));
    // It is the page as the server has it that shows it again.
    await waitFor(() => expect(names()[1]).toBe(b.title));
  });

  it("takes changes back and makes them again from the keyboard, but not while a name is typed", async () => {
    const { calls, user } = await editing(board({ steps: { undo: 3, redo: 2 } }));
    await user.keyboard("{Control>}z{/Control}");
    await waitFor(() => expect(last(calls)).toEqual([`POST ${AT}/undo`, { sure: false }]));
    await user.keyboard("{Meta>}{Shift>}z{/Shift}{/Meta}");
    await waitFor(() => expect(last(calls)).toEqual([`POST ${AT}/redo`, { sure: false }]));
    const before = sent(calls).length;
    await user.type(screen.getAllByLabelText("Navn på kortet")[0], "x");
    await user.keyboard("{Control>}z{/Control}");
    expect(sent(calls)).toHaveLength(before);
  });

  it("lists the colours mixed on the page for every tile", async () => {
    const { calls, user } = await editing(board({ own_colours: ["light-dark(#8a7a00, #ffee00)"] }));
    const d = board();
    const at = d.tiles.findIndex((x) => x.form === "line" || x.form === "column");
    const colour = within(await tools(user, d.tiles[at].title)).getAllByLabelText(/^Farge på/)[0];
    await user.selectOptions(colour, "Egen farge (#8a7a00)");
    await waitFor(() => expect(last(calls)[1].look.colors[0].color).toBe("light-dark(#8a7a00, #ffee00)"));
    // One more is mixed in the browser's own colour field, and sent once, when that is closed.
    await user.selectOptions(colour, "Egen farge…");
    const field = document.querySelector<HTMLInputElement>("input[type=color]")!;
    fireEvent.input(field, { target: { value: "#112233" } });
    field.dispatchEvent(new Event("change", { bubbles: true }));
    await waitFor(() => expect(last(calls)[1].look.colors[0].color).toBe("#112233"));
    expect(document.querySelector("input[type=color]")).toBeNull();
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
    await tools(user, a.title);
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
    // Said once for the page, under it, and not under the number.
    expect(tile).not.toHaveTextContent(/kontrollert/);
    expect(document.querySelector(".sv-signed")).toHaveTextContent("1 tall på denne siden er ikke kontrollert ennå.");
    await tools(user, "Laget for hånd");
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
    await tools(user, board().tiles[0].title);
    await user.click(screen.getByRole("button", { name: `Flytt ${board().tiles[0].title} bakover` }));
    expect(await screen.findByText(/Endringen ble ikke lagret/)).toHaveTextContent("Dashbordet er publisert.");
    await waitFor(() => expect(names()[0]).toBe(board().tiles[0].title));
  });
});

describe("the look of the whole board", () => {
  it("sets a theme, a background colour and a font, with text that can be read there", async () => {
    const { calls, user } = await editing();
    await user.click(screen.getByRole("button", { name: "Utseende" }));
    await user.selectOptions(screen.getByLabelText("Tema"), "Natt");
    await waitFor(() => expect(last(calls)).toEqual([`PATCH ${AT}`, { theme: { name: "night" } }]));
    const box = document.querySelector<HTMLElement>(".sv-themed")!;
    expect(box.style.getPropertyValue("--havn-bg")).toBe(THEMES.night.background);
    await user.selectOptions(screen.getByLabelText("Skrift"), "Klassisk");
    await waitFor(() => expect(last(calls)).toEqual([`PATCH ${AT}`, { theme: { name: "night", font: "serif" } }]));
    await user.selectOptions(screen.getByLabelText("Tema"), "Som havn");
    await user.selectOptions(screen.getByLabelText("Skrift"), "Vanlig (Outfit)");
    await waitFor(() => expect(last(calls)).toEqual([`PATCH ${AT}`, { theme: {} }]));
    expect(document.querySelector(".sv-themed")).toBeNull();
  });

  it("keeps every text at 4.5 to 1 and every line at 3 to 1, whatever colour is chosen", () => {
    const some = Object.values(THEMES).map((x) => [x.background, x.accent] as const);
    const all = ["#000000", "#777777", "#808080", "#ff0000", "#00ff00", "#0000ff", "#ffff00", "#767676", "#ffffff", "#7a4fd8"].map((x) => [x, undefined] as const);
    for (const [background, accent] of [...some, ...all]) {
      const c = coloursOn(background, accent);
      for (const on of [c.page, c.tile]) {
        expect(contrast(c.text, on), `${background} text`).toBeGreaterThanOrEqual(4.5);
        expect(contrast(c.soft, on), `${background} soft`).toBeGreaterThanOrEqual(4.5);
        expect(contrast(c.accent, on), `${background} accent`).toBeGreaterThanOrEqual(3);
      }
    }
  });
});

describe("the period of the board and one's own", () => {
  const usual = board().period.id;

  it("says that a period is the reader's own, and goes back with one press", async () => {
    localStorage.setItem(`havn_simple_period_${ID}`, "last_year");
    const d = board({ usual_period: usual });
    const calls = serve(answers({ ...d, period: { ...d.period, id: "last_year" } }));
    show(<Dashboard id={ID} />);
    expect(await screen.findByText(/^Bare du ser denne perioden\./)).toBeInTheDocument();
    const before = calls.length;
    await userEvent.setup().click(screen.getByRole("button", { name: /^Tilbake til/ }));
    await waitFor(() => expect(localStorage.getItem(`havn_simple_period_${ID}`)).toBe(""));
    // The page reads other periods ahead as well.
    await waitFor(() => expect(calls.slice(before).some((c) => c.at.startsWith(`GET ${AT}`) && !c.at.includes("period="))).toBe(true));
    expect(sent(calls)).toEqual([]);
  });

  it("makes the reader's own period the one everybody sees, with one press", async () => {
    localStorage.setItem(`havn_simple_period_${ID}`, "last_year");
    const d = board({ usual_period: usual });
    const calls = serve(answers({ ...d, period: { ...d.period, id: "last_year" } }));
    show(<Dashboard id={ID} />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Bruk den for alle" }));
    await waitFor(() => expect(JSON.stringify(sent(calls))).toContain('"period":"last_year"'));
    expect(localStorage.getItem(`havn_simple_period_${ID}`)).toBe("");
  });

  it("says which days a period that follows the calendar is", async () => {
    const d = board({ usual_period: "yesterday" });
    await open({ ...d, period: { ...d.period, id: "yesterday", start: "2026-12-27", end: "2026-12-28" } });
    expect(screen.getByText("27. des. 2026.")).toBeInTheDocument();
  });

  it("says nothing when it is the board's own", async () => {
    await open(board({ usual_period: usual }));
    expect(screen.queryByText(/Bare du ser/)).toBeNull();
  });

  it("says that the running month is left out of the last twelve, and adds it with one press", async () => {
    const at = { ...board().period, id: "last12", start: "2025-12-01", end: "2026-12-01", last: "2026-12-14" };
    const { calls, user } = await open(board({ usual_period: "last12", period: at }));
    expect(screen.getByText(/Desember er ikke over, og er ikke med\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Ta med desember" }));
    await waitFor(() => expect(calls.some((c) => c.at.includes("period=last12_now"))).toBe(true));
    expect(datesOf("last12_now")).toBe("Last 12 months and this one");
    cleanup();
    await open(board({ usual_period: "last12", period: { ...at, last: "2026-11-30" } }));
    expect(screen.queryByText(/er ikke over/)).toBeNull();
  });

  it("is the board's for everybody when it is chosen while the board is being changed", async () => {
    const { calls, user } = await editing(board({ usual_period: usual }));
    await user.click(screen.getByRole("button", { name: "I fjor" }));
    await waitFor(() => expect(last(calls)).toEqual([`PATCH ${AT}`, { period: "last_year" }]));
    expect(localStorage.getItem(`havn_simple_period_${ID}`) || null).toBeNull();
  });
});

describe("what can be done with the whole board", () => {
  it("says once that the figures are checked", async () => {
    const d = board();
    const fine = { ...d.tiles[0].trust!, stale: false, checks: d.tiles[0].trust!.checks.filter((c) => c.status === "pass"), refresh: { running: false, failed: false } };
    await open({ ...d, tiles: d.tiles.map((x, i) => (i < 2 ? { ...x, trust: fine } : x)) });
    expect(screen.getAllByText(/tallene her er kontrollert/)).toHaveLength(1);
    for (const tile of screen.getAllByRole("article").slice(0, 2)) expect(tile).not.toHaveTextContent("Kontrollert");
  });

  it("copies it", async () => {
    const { user } = await open(board(), (at) => ({ body: { id: at.includes("/copy") ? "new" : ID, title: "", answers: [], contents: [] } }));
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Lag en kopi" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/d/new"));
  });

  it("can be brought back after it was deleted", async () => {
    const bin = [{ id: "b1", title: "Salg i fjor", by: "kari", deleted_at: "2026-12-20T10:00:00", until: "2027-01-19T10:00:00" }];
    const calls = serve((at) => (at.startsWith("GET /simple/dashboards?") ? { body: list({ bin }) } : { body: { id: "b1", title: "Salg i fjor", answers: [], contents: [] } }));
    window.history.replaceState({ deleted: "b1" }, "", "/simple/d");
    show(<Dashboards />);
    expect(await screen.findByText(/Salg i fjor er slettet/)).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Papirkurv (1)" }));
    await user.click(screen.getByRole("button", { name: "Hent tilbake Salg i fjor" }));
    await waitFor(() => expect(sent(calls)[0][0]).toBe("POST /simple/dashboards/b1/take-out"));
  });

  it("renames, copies and deletes from the list, and asks before it deletes", async () => {
    const found = [{ id: "a", title: "Penger", updated_at: null, answers: [], contents: [] }, { id: "b", title: "Salg", updated_at: null, answers: [], contents: [] }];
    const calls = serve((at) => (at.startsWith("GET /simple/dashboards?") ? { body: list({ dashboards: found }) } : at.startsWith("GET") ? { body: { answers: [] } } : { body: { id: "a", title: "Kasse", answers: [], contents: [] } }));
    show(<Dashboards />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Mer om Penger" }));
    await user.click(screen.getByRole("menuitem", { name: "Gi nytt navn" }));
    await user.keyboard(" i år{Enter}");
    await waitFor(() => expect(sent(calls)).toEqual([["PATCH /simple/dashboards/a", { title: "Penger i år" }]]));
    await user.click(await screen.findByRole("button", { name: "Mer om Salg" }));
    await user.click(screen.getByRole("menuitem", { name: "Slett dashbordet" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Salg.");
    expect(sent(calls)).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Slett dashbordet" }));
    await waitFor(() => expect(last(calls)[0]).toBe("DELETE /simple/dashboards/b"));
  });

  it("shows what an answer looks like before it is chosen", async () => {
    const { slug } = list().answers.find((a) => a.title === "Omsetning per måned")!;
    const answer = { slug, title: "Omsetning per måned", updated_at: null, status: "ok", preview: null, caveat: null, checks: [], chart: { type: "bar" },
      headline: { value: 3, metric: "revenue", grain: "month", unit: "kr", period: "2026-02-01", periods: [["2026-02-01", 3], ["2026-01-01", 2]] } };
    await editing(board(), (at) => (at.startsWith("GET /simple/home") ? { body: { answers: [answer] } } : undefined) as any);
    const row = (await screen.findAllByRole("button", { name: "Legg til Omsetning per måned" }))[0].closest("li")!;
    await waitFor(() => expect(row.querySelector(".hv-chart")).not.toBeNull());
  });

  it("points up and down where the tiles stand under each other", async () => {
    const top = vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
      return this.dataset.tile ? [...this.parentElement!.children].indexOf(this) * 100 : 0;
    });
    const { user } = await editing();
    const { title } = board().tiles[1];
    const box = await tools(user, title);
    expect(within(box).getByRole("button", { name: `Flytt ${title} fram` })).toHaveTextContent("↑");
    expect(within(box).getByRole("button", { name: `Flytt ${title} bakover` })).toHaveTextContent("↓");
    top.mockRestore();
  });

  it("says what to do first when there is no data yet: one thing, the same as on the next page", async () => {
    serve(() => ({ body: list({ dashboards: [], answers: [], has_data: false }) }));
    show(<Dashboards />);
    expect(await screen.findByText(/Koble til en datakilde først/)).toBeInTheDocument();
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Koble til en datakilde"]);
  });

  it("takes a text, and lets a tile stand first, be as wide as the page and higher", async () => {
    const d = board();
    const { calls, user } = await editing({ ...d, tiles: d.tiles.map((x) => ({ ...x, height: "" as const })) });
    await user.click(screen.getByRole("button", { name: "Skriv en tekst" }));
    await user.type(screen.getByLabelText("Skriv en tekst"), "Husk varetellingen 🎄");
    await user.click(screen.getByRole("button", { name: "Legg til" }));
    await waitFor(() => expect(last(calls)).toEqual([`POST ${AT}/tiles`, { text: "Husk varetellingen 🎄" }]));
    const [first, , third] = d.tiles;
    await tools(user, third.title);
    await user.click(screen.getByRole("button", { name: `Flytt ${third.title} først` }));
    await waitFor(() => expect(last(calls)[1].move).toEqual({ tile: third.id, to: 0 }));
    await tools(user, first.title);
    await user.selectOptions(screen.getAllByLabelText("Bredde")[0], "Full bredde");
    await waitFor(() => expect(last(calls)).toMatchObject([`PATCH ${AT}/tiles/${first.id}`, { size: "full" }]));
    await user.selectOptions(screen.getAllByLabelText("Høyde")[0], "Høy");
    await waitFor(() => expect(last(calls)).toEqual([`PATCH ${AT}/tiles/${first.id}`, { height: "high" }]));
  });
});

describe("how amounts are written", () => {
  const one = (look: object) => ({ ...board().tiles[0], form: "table" as const, unit: null, value: 4608716.61, change: null, also: [], look, metric: "sum",
    table: { columns: [{ name: "name", type: "VARCHAR" }, { name: "sum", type: "DECIMAL(18,2)" }, { name: "price", type: "DECIMAL(18,2)" }], rows: [["Bor", 1157845.45, 12.5], ["Skrue", 450120.93, 7.25]], row_count: 2, truncated: false } });
  const said = (look: object) => {
    cleanup();
    show(<Tile tile={one(look) as unknown as TileData} />);
    return plain(document.querySelector(".sv-tile")!.textContent);
  };

  it("is whole kroner from a thousand up, in the figure and in the table, and a small price keeps its decimals", () => {
    const text = said({});
    for (const x of ["4 608 717", "1 157 845", "450 121", "12,50"]) expect(text).toContain(x);
    expect(text).not.toContain(",45");
  });

  it("has two decimals or thousands when somebody chose that, and says so", () => {
    expect(said({ amounts: "ore" })).toContain("4 608 716,61");
    expect(said({ amounts: "ore" })).toContain("450 120,93");
    const text = said({ amounts: "thousand" });
    for (const x of ["4 609 tusen kr", "1 158", "12,50", "Beløp i 1000 kroner."]) expect(text).toContain(x);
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
  const links = () => [...document.querySelectorAll<HTMLAnchorElement>('a[href^="/data/"]')];

  it("leads to the same dashboard there, ready to be changed, and to each tile's editor while changing", async () => {
    const user = await openAs(true);
    await user.click(screen.getByRole("button", { name: "Mer" }));
    expect(links().map((a) => [a.textContent, a.getAttribute("href")])).toEqual([["Rediger i ingeniørvisningen", `${AT_ENGINEER}?edit=1`]]);
    await user.click(screen.getByRole("button", { name: "Endre" }));
    const first = board().tiles[0];
    // With the rest of how a tile looks, for the tiles that have something to choose there.
    for (const x of board().tiles) {
      const tile = within(await tools(user, x.title)).getByRole("link", { name: `Rediger ${x.title} i ingeniørvisningen` });
      expect(tile.getAttribute("href")).toBe(`${AT_ENGINEER}?widget=${x.id}`);
    }
    const tile = within(await tools(user, first.title)).getByRole("link", { name: `Rediger ${first.title} i ingeniørvisningen` });
    // An ordinary link: the other view is another application, and "/" opens it as long as the tab is open.
    document.addEventListener("click", (e) => e.preventDefault(), { once: true });
    await user.click(tile);
    expect(sessionStorage.getItem("havn_view")).toBe("engineer");
    sessionStorage.clear();
  });

  it("is in English too", async () => {
    serve(answers());
    show(
      <EngineerContext.Provider value>
        <Dashboard id={ID} />
      </EngineerContext.Provider>,
      "en",
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: "More" }));
    expect(screen.getByRole("menuitem", { name: "Edit in the engineer view" })).toBeTruthy();
  });

  it("is not shown to an account that may not open that view, or may not change the dashboard", async () => {
    const user = await openAs(false);
    await user.click(screen.getByRole("button", { name: "Endre" }));
    await user.click(screen.getByRole("button", { name: "Mer" }));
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
    expect(text({ trust: { ...trust, checks: [{ id: "control_x", label: "Hovedboken", status: "pass" }], stale: true } })).toContain(
      "Ikke kontrollert etter siste oppdatering.",
    );
    expect(text({ trust: { ...trust, checks: [{ id: "c", label: "Hovedboken", status: "fail", detail: "Avviker med 10,00" }] } })).toContain(
      "Hovedboken: Avviker med 10,00.",
    );
    expect(text({ trust: { ...trust, refresh: { running: false, failed: true } } })).toContain("Siste oppdatering feilet.");
  });

  it("says once for the page that figures are not checked, and lets an editor put their name to them", async () => {
    const trust = board().tiles[0].trust!;
    const tiles = [tile({ trust: { ...trust, checks: [] } }), tile({ id: "w8", source: "metric", trust: null })];
    const sign = vi.fn();
    const { container, rerender } = show(<PageChecked tiles={tiles} sign={sign} />);
    expect(container).toHaveTextContent("Tallene på denne siden er ikke kontrollert ennå.");
    await userEvent.setup().click(screen.getByRole("button"));
    expect(sign).toHaveBeenCalledWith(true);
    rerender(<PageChecked tiles={tiles} signed={{ name: "Kari Lie", at: "2026-12-01T10:00:00Z", holds: true }} />);
    expect(container.textContent).toMatch(/Kari Lie/);
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<PageChecked tiles={[board().tiles[0]]} sign={sign} />);
    expect(container).toBeEmptyDOMElement();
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
      hidden: "Svaret bygger på noe som er skjult her, for eksempel navn på kunder.",
      failed: "Tallet kunne ikke hentes.",
      deleted: "Svaret er slettet.",
    }))
      expect(text({ problem: problem as TileData["problem"], value: null })).toContain(words);
    expect(text({ problem: "hidden", value: null, hidden_by: "geir" })).toContain("geir har skjult disse tallene.");
    expect(text({ problem: "hidden", value: null, hidden_by: null })).toContain("Disse tallene er skjult.");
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
    change.previous = 14_002_689;
    change.difference = 1_999_139;
    change.percent = 14.3;
    // Their own sum stands with it, since the one above is of more.
    expect(text({ from: "2026-01-01", to: "2027-01-01", change })).toContain("Januar til november 2026: 16 001 828, +14,3 % mot januar til november 2025");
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

  it("has more tiles in a row on a broad screen, and rows about as full as each other", () => {
    // Five tiles that take three rows of an ordinary screen take two of a large one.
    expect(twelfths(["wide", "wide", "wide", "small", "full"], 6)).toEqual([4, 4, 4, 3, 9]);
    expect(twelfths(["wide", "wide", "wide", "small", "full"], 4)).toEqual([6, 6, 8, 4, 12]);
    // Not six and one alone across the page.
    expect(twelfths(Array(7).fill("small"), 6)).toEqual([3, 3, 3, 3, 4, 4, 4]);
    expect(twelfths([], 4)).toEqual([]);
  });
});

describe("the list of dashboards", () => {
  it("names what each one holds, and starts an empty one", async () => {
    const calls = serve((at) => (at.startsWith("GET") ? { body: list() } : { body: { id: "new1", title: "Oversikt", answers: [], contents: [] } }));
    show(<Dashboards />);
    expect(await screen.findByRole("link", { name: /Oversikt/ })).toHaveTextContent(/og 2 til/);
    await userEvent.click(screen.getByRole("button", { name: "Nytt dashbord" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /^Start med et tomt/ }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/d/new1"));
    expect(sent(calls)).toEqual([["POST /simple/dashboards", { title: "Oversikt", answer: null }]]);
  });

  it("says what a dashboard is while there is none", async () => {
    serve(() => ({ body: list({ dashboards: [], answers: [] }) }));
    show(<Dashboards />);
    expect(await screen.findByRole("heading", { name: "Ingen dashbord er laget ennå." })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lag dashbord for meg" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start med et tomt" })).toBeNull();
  });
});

describe("from an answer", () => {
  const card = (id: string, over = {}) => ({ id, title: `D ${id}`, updated_at: null, answers: [], contents: [], ...over });
  const press = async (over: Partial<DashboardList>) => {
    const said: any[] = [];
    const calls = serve((at) => (at.startsWith("GET") ? { body: list(over) } : { body: card("a", { title: "Penger" }) }));
    show(<AddToDashboard slug="svar" say={(x) => said.push(x)} />);
    const button = await screen.findByRole("button", { name: "Legg på dashbord" });
    await act(() => userEvent.click(button));
    await waitFor(() => expect(said.length + screen.queryAllByRole("menu").length + screen.queryAllByRole("dialog").length).toBeGreaterThan(0));
    return { calls, said };
  };

  it("makes a new one when there is none, and says so", async () => {
    const { calls, said } = await press({ dashboards: [] });
    expect(sent(calls)).toEqual([["POST /simple/dashboards", { title: "Oversikt", answer: "svar" }]]);
    show(<div data-testid="said">{said[0]}</div>);
    expect(screen.getByTestId("said")).toHaveTextContent("Svaret ligger på et nytt dashbord, Penger.");
  });

  it("asks which also when there is only one: nobody has chosen it", async () => {
    const { calls, said } = await press({ dashboards: [card("a")] });
    expect(sent(calls)).toEqual([]);
    await userEvent.click(screen.getByRole("menuitem", { name: "D a" }));
    expect(sent(calls)).toEqual([["POST /simple/dashboards/a/tiles", { answer: "svar" }]]);
    await waitFor(() => expect(said).toHaveLength(1));
  });

  it("does not put the same answer on twice", async () => {
    const { calls } = await press({ dashboards: [card("a", { answers: ["svar"] })] });
    await userEvent.click(screen.getByRole("menuitem", { name: "D a" }));
    expect(sent(calls)).toEqual([]);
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
