import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Export from "../pages/Export";
import Exports from "../pages/Exports";
import { matchRoute } from "../route";
import { STEPS } from "../steps";
import type { ExportList, ExportPage } from "../types";
import { makeStep, serve, show, type Handler } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const may = { make: true, run: true, fetch: true, engineer: true };
const run = { status: "success", at: "2026-12-10T06:00:00+00:00", duration_ms: 400, error: null };
const card = {
  name: "kundeliste",
  path: "export/kundeliste.py",
  title: "Kundeliste",
  description: "Alle kunder i én Excel-fil.",
  last_run: run,
  files: [{ name: "kunder.xlsx", size: 20480, made_at: "2026-12-10T06:00:00+00:00" }],
  uses_out: true,
  running: false,
};
const page = (over: Partial<ExportPage> = {}): ExportPage => ({
  ...card,
  schedule: { selected: "weekly", cron: "0 7 * * 1", timezone: "Europe/Oslo", options: ["daily", "weekly", "monthly", "manual"] },
  can: may,
  ...over,
});
const shownFile = {
  ok: true,
  error: null,
  children: [
    { kind: "table", title: "kunder.xlsx", caption: "40 rader. De 20 første vises.", columns: ["Kunde", "Omsetning"], rows: [["Aasen AS", 1200.5]] },
    { kind: "code", label: "merknad.txt", value: "Laget av havn" },
    { kind: "note", tone: "info", value: "Ville sendt 40 kunder til Mailer" },
  ],
};

describe("the list of exports", () => {
  it("has a page of its own, and one for each export", () => {
    expect(matchRoute("/simple/exports")).toEqual({ page: "exports" });
    expect(matchRoute("/simple/exports/kundeliste")).toEqual({ page: "export", name: "kundeliste" });
  });

  it("says how each one stands and offers a new one to those who may make one", async () => {
    const list: ExportList = { exports: [{ ...card, schedule: "weekly" }, { ...card, name: "b", title: "Ny", last_run: null, schedule: null }], can: may };
    serve(() => ({ body: list }));
    show(<Exports />);
    expect(await screen.findByRole("link", { name: /Kundeliste/ })).toHaveAttribute("href", "/simple/exports/kundeliste");
    expect(screen.getByText(/Kjørte sist .* Kjører hver mandag kl\. 07\./)).toBeInTheDocument();
    expect(screen.getByText("Har ikke kjørt ennå. Kjører etter en plan satt i ingeniørvisningen.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lag en eksport" })).toBeInTheDocument();
  });

  it("offers nothing to make for someone who may only look", async () => {
    serve(() => ({ body: { exports: [], can: { ...may, make: false, run: false, fetch: false } } }));
    show(<Exports />);
    expect(await screen.findByText("Det finnes ingen eksporter ennå.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lag en eksport" })).toBeNull();
  });
});

describe("one export", () => {
  const server = (over: Partial<ExportPage> = {}, more: Handler = () => ({ body: {} })): Handler => (at, init) =>
    at === "GET /simple/exports/kundeliste" ? { body: page(over) } : more(at, init);

  it("fetches its file at once when it has just been made, and only then", async () => {
    const calls = serve((at) => (at.includes("/files/") ? { body: "x" } : { body: page({}) }));
    const fetches = () => calls.filter((c) => c.at.includes("/files/"));
    show(<Export name="kundeliste" />);
    await screen.findByRole("heading", { level: 1 });
    expect(fetches()).toHaveLength(0);
    cleanup();
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    window.history.replaceState(null, "", "/simple/exports/kundeliste?made=1");
    show(<Export name="kundeliste" />);
    expect(await screen.findByText(/^Filen er lastet ned/)).toBeInTheDocument();
    expect(fetches()).toHaveLength(1);
    expect(window.location.search).toBe("");
    window.history.replaceState(null, "", "/");
  });

  it("says so when nothing on the server starts the schedule", async () => {
    const weekly = { ...page({}).schedule, scheduler_runs: false };
    serve(server({ schedule: weekly }));
    const { unmount } = show(<Export name="kundeliste" />);
    expect(await screen.findByText(/Ingenting starter av seg selv ennå/)).toBeInTheDocument();
    unmount();
    serve(server({ schedule: { ...weekly, selected: "manual" } }));
    show(<Export name="kundeliste" />);
    await screen.findByText(/Klokkeslett|Europe/);
    // What the page showed last stands until the server has answered.
    await waitFor(() => expect(screen.queryByText(/Ingenting starter av seg selv/)).toBeNull());
  });

  it("previews what it would make as files with their rows, and never as a script", async () => {
    const calls = serve(server({}, (at) => (at.startsWith("POST /simple/exports/kundeliste/preview") ? { body: shownFile } : { body: {} })));
    show(<Export name="kundeliste" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Forhåndsvis" }));
    expect(await screen.findByRole("heading", { name: "kunder.xlsx" })).toBeInTheDocument();
    expect(screen.getByText("40 rader. De 20 første vises.")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Omsetning" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Aasen AS" })).toBeInTheDocument();
    expect(screen.getByText("Laget av havn")).toBeInTheDocument();
    expect(screen.getByText("Ville sendt 40 kunder til Mailer")).toBeInTheDocument();
    expect(screen.getByText("Ingenting ble lagret eller sendt.")).toBeInTheDocument();
    expect(calls.map((c) => c.at)).toContain("POST /simple/exports/kundeliste/preview?locale=nb");
  });

  it("runs, and asks how it stands until the run is over", async () => {
    let asked = 0;
    const calls = serve((at) => {
      if (at === "GET /simple/exports/kundeliste") return { body: page({ running: asked++ === 1 }) };
      return { body: { status: "started" } };
    });
    show(<Export name="kundeliste" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Kjør nå" }));
    expect(await screen.findByRole("button", { name: "Kjører nå" })).toBeDisabled();
    await waitFor(() => expect(screen.getByRole("button", { name: "Kjør nå" })).toBeEnabled(), { timeout: 5000 });
    expect(calls.map((c) => c.at)).toContain("POST /simple/exports/kundeliste/run");
  });

  it("changes how often it runs", async () => {
    const calls = serve(server({}, () => ({ body: { ...page().schedule, selected: "manual", cron: null } })));
    show(<Export name="kundeliste" />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByRole("combobox", { name: "Hvor ofte den kjører" }), "manual");
    await waitFor(() => expect(screen.getByText(/Kjører bare når noen ber om det\./)).toBeInTheDocument());
    expect(calls[calls.length - 1]).toEqual({ at: "PUT /simple/exports/kundeliste/schedule", body: { selected: "manual" } });
  });

  it("asks before it is removed", async () => {
    const calls = serve(server());
    show(<Export name="kundeliste" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Fjern eksporten" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Fjerne eksporten og filene den har laget?");
    expect(calls.some((c) => c.at.startsWith("DELETE"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Fjern eksporten" }));
    await waitFor(() => expect(calls[calls.length - 1]?.at).toBe("DELETE /simple/exports/kundeliste"));
  });

  it("shows the last error, and only what a reader may do", async () => {
    serve(server({ last_run: { ...run, status: "error", error: "Mailer svarte 401" }, can: { make: false, run: true, fetch: false, engineer: false } }));
    show(<Export name="kundeliste" />);
    expect(await screen.findByText("Mailer svarte 401")).toBeInTheDocument();
    expect(screen.getByText(/Stoppet sist den kjørte/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Last ned/ })).toBeNull();
    expect(screen.getByText(/du kan ikke laste dem ned/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mer" })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("links to its script in the engineer view for those who work there", async () => {
    serve(server());
    show(<Export name="kundeliste" />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Mer" }));
    expect(screen.getByRole("menuitem", { name: "Åpne i ingeniørvisningen" })).toHaveAttribute("href", "/build?file=export%2Fkundeliste.py");
    expect(screen.getByRole("button", { name: "Last ned kunder.xlsx" })).toBeInTheDocument();
  });
});

describe("files that are looked at", () => {
  const server = (over: Partial<ExportPage> = {}, more: Handler = () => ({ body: {} })): Handler => (at, init) =>
    at === "GET /simple/exports/kundeliste" ? { body: page(over) } : more(at, init);
  const addresses = () => {
    let n = 0;
    URL.createObjectURL = vi.fn(() => `blob:fil-${++n}`);
    URL.revokeObjectURL = vi.fn();
  };
  const views = {
    ok: true,
    error: null,
    children: [
      { kind: "view", title: "styret.pdf", caption: "PDF, 4 sider. De 3 første sidene vises.", view: "pdf", token: "tok-tok-tok-tok-tok", file: "0.pdf", pages: ["0-1.png", "0-2.png"] },
      { kind: "view", title: "topp.svg", caption: "Bilde, 3 kB.", view: "image", token: "tok-tok-tok-tok-tok", file: "1.svg", pages: [] },
      { kind: "view", title: "side.html", caption: "Nettside, 2 kB.", view: "page", token: "tok-tok-tok-tok-tok", file: "2.html", pages: [] },
    ],
  };

  it("shows a PDF as pictures of its pages, a drawing as a picture and a web page in a frame that runs nothing", async () => {
    addresses();
    const calls = serve(server({}, (at) => (at.startsWith("POST /simple/exports/kundeliste/preview") ? { body: views } : { body: "<h1>Topp fem</h1>" })));
    show(<Export name="kundeliste" />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Forhåndsvis" }));
    expect(await screen.findByRole("img", { name: "0.pdf, 1" })).toHaveAttribute("src", expect.stringMatching(/^blob:/));
    expect(screen.getByRole("img", { name: "0.pdf, 2" })).toBeInTheDocument();
    expect(screen.getByText("PDF, 4 sider. De 3 første sidene vises.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Åpne PDF-en i en egen fane" })).toHaveAttribute("href", expect.stringMatching(/^blob:/));
    expect(await screen.findByRole("img", { name: "1.svg" })).toBeInTheDocument();
    const frame = await screen.findByTitle("2.html");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame.getAttribute("srcdoc")).toContain("Topp fem");
    expect(frame).not.toHaveAttribute("src");
    const fetched = calls.map((c) => c.at).filter((at) => at.includes("/previews/"));
    expect(fetched).toEqual(expect.arrayContaining([
      "GET /simple/exports/previews/tok-tok-tok-tok-tok/0.pdf",
      "GET /simple/exports/previews/tok-tok-tok-tok-tok/0-1.png",
      "GET /simple/exports/previews/tok-tok-tok-tok-tok/1.svg",
      "GET /simple/exports/previews/tok-tok-tok-tok-tok/2.html",
    ]));
  });

  it("says so when a kept preview is gone", async () => {
    addresses();
    serve(server({}, (at) => (at.startsWith("POST /simple/exports/kundeliste/preview") ? { body: { ...views, children: views.children.slice(1, 2) } } : { status: 404, body: { detail: "gone" } })));
    show(<Export name="kundeliste" />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Forhåndsvis" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Filen kan ikke vises nå. Lag forhåndsvisningen på nytt.");
  });

  it("shows a PDF from the last run, in the browser's own viewer where the server draws no pictures", async () => {
    addresses();
    const files = [{ name: "styret.pdf", size: 9000, made_at: run.at }, ...card.files];
    const calls = serve(server({ files }, (at) => (at === "GET /simple/exports/kundeliste/pages/styret.pdf" ? { body: { pages: 0 } } : { body: {} })));
    show(<Export name="kundeliste" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Vis styret.pdf" }));
    const frame = await screen.findByTitle("styret.pdf");
    expect(frame.getAttribute("src")).toMatch(/^blob:.*#toolbar=0/);
    expect(calls.map((c) => c.at)).toContain("GET /simple/exports/kundeliste/files/styret.pdf");
    expect(screen.queryByRole("button", { name: "Vis kunder.xlsx" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Skjul" }));
    expect(screen.queryByTitle("styret.pdf")).toBeNull();
  });

  it("shows the pictures of a last-run PDF where the server draws them, and nothing to a reader who may not fetch", async () => {
    addresses();
    const files = [{ name: "styret.pdf", size: 9000, made_at: run.at }];
    const calls = serve(server({ files }, (at) => (at === "GET /simple/exports/kundeliste/pages/styret.pdf" ? { body: { pages: 2 } } : { body: {} })));
    const first = show(<Export name="kundeliste" />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Vis styret.pdf" }));
    expect(await screen.findByRole("img", { name: "styret.pdf, 2" })).toBeInTheDocument();
    expect(calls.map((c) => c.at)).toContain("GET /simple/exports/kundeliste/pages/styret.pdf?page=2");
    first.unmount();

    serve(server({ files, can: { ...may, fetch: false } }));
    show(<Export name="kundeliste" />);
    expect(await screen.findByText(/styret\.pdf/)).toBeInTheDocument();
    // What the page showed last stands until the server has answered.
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Vis/ })).toBeNull());
  });
});

describe("the preview step", () => {
  it("shows the files and asks for words before it sends a change", async () => {
    const send = vi.fn();
    const Step = STEPS.compose;
    const step = makeStep("compose", { children: shownFile.children }, {
      actions: [{ id: "save", label: "Lagre og kjør nå", kind: "primary" }, { id: "change", label: "Endre", kind: "secondary" }],
      free_text: { enabled: true, placeholder: "Ta med e-post" },
    });
    show(<Step step={step} session={{ id: "ws_1" } as any} sending={false} fieldErrors={{}} cancel={vi.fn()}
      send={(action, values) => send(action, typeof values === "function" ? (values as () => unknown)() : values)} />);
    const user = userEvent.setup();
    expect(screen.getByRole("heading", { name: "kunder.xlsx" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Endre" }));
    expect(screen.getByRole("button", { name: "Tilbake til forhåndsvisningen" })).toBeInTheDocument();
    await user.type(screen.getByRole("textbox"), "Bare aktive kunder");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(send).toHaveBeenCalledWith("change", { text: "Bare aktive kunder" });
  });
});
