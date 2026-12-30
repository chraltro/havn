import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { BiConnection } from "../bi";
import Connect from "./Connect";
import Home from "../../simple/pages/Home";
import { seen } from "../../simple/seen";
import { matchRoute } from "../../simple/route";
import { fixtures, serve, show, type Handler } from "../../simple/test/helpers";

const who = vi.hoisted(() => vi.fn((): object | null => null));
vi.mock("../../AuthContext", async (real) => ({ ...(await real<object>()), useMe: who }));

afterEach(() => {
  cleanup();
  who.mockReset().mockReturnValue(null);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const postgres = { enabled: true, host: "tall.example.no", port: 5433, database: "havn", encrypted: true, tls: "required" as const, local_only: false };
const connection = (over: Partial<BiConnection["postgres"]> = {}): BiConnection => ({
  username: "ola",
  postgres: { ...postgres, ...over },
  odata: { url: "https://tall.example.no/odata/" },
});
const gold = [
  { schema: "gold", name: "margin_per_month", type: "BASE TABLE" },
  { schema: "gold", name: "outstanding", type: "BASE TABLE" },
];
const raw = ["a", "b", "c", "d", "e"].map((name) => ({ schema: "landing", name, type: "BASE TABLE" }));
const own = [{ schema: "_havn", name: "users", type: "BASE TABLE" }, { schema: "information_schema", name: "tables", type: "VIEW" }];
const described: Record<string, string> = { "gold.margin_per_month": "Én måned med omsetning og bruttofortjeneste" };

const server = (with_: BiConnection = connection(), tables = [...raw, ...gold, ...own]): Handler => (at) => {
  if (at === "GET /bi/connection") return { body: with_ };
  if (at === "GET /bi/tables")
    return { body: { tables: tables.map((t) => ({ schema: t.schema, name: t.name, description: described[`${t.schema}.${t.name}`] ?? "" })) } };
  return { status: 404, body: {} };
};

/** A server that also hands out files, named as the real one names them. */
function serveFiles(handler: Handler, fileStatus = 200) {
  const asked: string[] = [];
  const saved: string[] = [];
  serve(handler);
  const answer = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (!/\.(pbids|tds)\b/.test(String(url))) return answer(url, init);
      asked.push(String(url));
      const name = String(url).includes("pbids") ? "tall.example.no.pbids" : "gold.margin_per_month.tds";
      return new Response(fileStatus === 200 ? "file" : JSON.stringify({ detail: "No table" }), {
        status: fileStatus,
        headers: { "Content-Disposition": `attachment; filename="${name}"` },
      });
    }),
  );
  URL.createObjectURL = vi.fn(() => "blob:fil");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
  return { asked, saved };
}

describe("the way into Power BI, Excel and Tableau", () => {
  it("has a page of its own", () => {
    expect(matchRoute("/simple/connect")).toEqual({ page: "connect" });
  });

  it("is one quiet link at the foot of the first page", async () => {
    const home = (bi: boolean) => serve((at) => (at.startsWith("GET /simple/home") ? { body: { ...structuredClone(fixtures.home), bi } } : { status: 404, body: {} }));
    home(false);
    show(<Home />);
    // It names what works.
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    expect(screen.getByRole("link", { name: "Tallene i Excel" })).toBeInTheDocument();
    expect(screen.queryByText(/Tableau/)).toBeNull();
    cleanup();
    seen.forget();
    home(true);
    show(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: "Mer i havn" }));
    const link = screen.getByRole("link", { name: /^Power\sBI, Excel og Tableau$/ });
    expect(link).toHaveAttribute("href", "/simple/connect");
    expect(link.closest("footer")).not.toBeNull();
  });

  it("says what one gets before one connects, by the names of the answers", async () => {
    const all = [{ schema: "landing", name: "orders", description: "" }, { schema: "gold", name: "margin", description: "One row per month", answers: [{ nb: "Margin per måned", en: "Margin per month" }] }];
    serve((at, body) => (at === "GET /bi/tables" ? { body: { tables: all } } : server(connection({ enabled: false }))(at, body)));
    show(<Connect />);
    const fold = await screen.findByRole("button", { name: "Se hva du får, 2 tabeller" });
    expect(screen.queryByText("Margin per måned")).toBeNull();
    await userEvent.click(fold);
    const rows = within(document.getElementById(fold.getAttribute("aria-controls")!)!).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual(["Margin per månedgold.margin", "landing.orders"]);
  });

  it("offers each tool one press and says what happens next", async () => {
    serve(server());
    show(<Connect />);
    expect(await screen.findByRole("heading", { name: /^Bruk tallene i Power\sBI, Excel eller Tableau$/ })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Åpne i Power BI" })).toBeEnabled();
    expect(screen.getByText("Skriv brukernavnet og passordet ditt i havn når Power BI spør.")).toBeInTheDocument();
    expect(screen.getByLabelText("Adressen Excel skal ha")).toHaveValue("https://tall.example.no/odata/");
    expect(screen.getByText("Lim inn adressen, og velg Grunnleggende.")).toBeInTheDocument();
    // Nothing stands in the way, so nothing is said about it.
    expect(screen.queryByText(/Administratoren/)).toBeNull();
    expect(screen.queryByText(/ikke kryptert/)).toBeNull();
  });

  it("lists the finished models first by what they hold, and folds the raw tables away", async () => {
    serve(server());
    show(<Connect />);
    const named = await screen.findByRole("button", { name: "Åpne gold.margin_per_month i Tableau" });
    expect(within(named.closest("li")!).getByText("Én måned med omsetning og bruttofortjeneste")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Åpne gold.outstanding i Tableau" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Åpne landing.a i Tableau" })).toBeNull();
    // havn's own tables and the database's catalog are not offered at all.
    await userEvent.setup().click(screen.getByRole("button", { name: "Flere tabeller (5)" }));
    expect(screen.getByRole("button", { name: "Åpne landing.a i Tableau" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /_havn|information_schema/ })).toBeNull();
  });

  it("shows a short list whole", async () => {
    serve(server(connection(), [raw[0], gold[0]]));
    show(<Connect />);
    expect(await screen.findByRole("button", { name: "Åpne landing.a i Tableau" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Flere tabeller/ })).toBeNull();
  });

  it("fetches the files as the signed-in user and saves them under the server's names", async () => {
    const { asked, saved } = serveFiles(server());
    show(<Connect />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Åpne i Power BI" }));
    await waitFor(() => expect(saved).toEqual(["tall.example.no.pbids"]));
    await user.click(screen.getByRole("button", { name: "Åpne gold.margin_per_month i Tableau" }));
    await waitFor(() => expect(saved).toHaveLength(2));
    expect(asked).toEqual(["/api/bi/powerbi.pbids?mode=DirectQuery", "/api/bi/tableau.tds?schema=gold&table=margin_per_month"]);
    expect(saved[1]).toBe("gold.margin_per_month.tds");
  });

  it("says so when a file does not come, and what to do", async () => {
    serveFiles(server(), 404);
    show(<Connect />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Åpne i Power BI" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Filen ble ikke hentet. Prøv igjen.");
  });

  it("gives the plain connection details, each with a button that copies it", async () => {
    const writeText = vi.fn(async () => {});
    serve(server());
    show(<Connect />);
    const user = userEvent.setup();
    // After setup: userEvent puts a clipboard of its own in place.
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const copy = await screen.findByRole("button", { name: "Kopier server" });
    expect(within(copy.closest("li")!).getByText("tall.example.no")).toBeInTheDocument();
    for (const what of ["port", "database", "brukernavn"]) expect(screen.getByRole("button", { name: `Kopier ${what}` })).toBeInTheDocument();
    await user.click(copy);
    expect(writeText).toHaveBeenCalledWith("tall.example.no");
    await waitFor(() => expect(copy).toHaveTextContent("Kopiert"));
    await user.click(screen.getByRole("button", { name: "Kopier adressen" }));
    expect(writeText).toHaveBeenLastCalledWith("https://tall.example.no/odata/");
    // One thing was copied last, and only that says so.
    await waitFor(() => expect(copy).toHaveTextContent("Kopier"));
  });

  it("is about Excel alone while the others are closed, and tells only an administrator how to open them", async () => {
    const off = server({ username: "ola", postgres: { enabled: false }, odata: { url: "https://tall.example.no/odata/" } });
    serve(off);
    show(<Connect />);
    expect(await screen.findByRole("heading", { name: "Bruk tallene i Excel" })).toBeInTheDocument();
    expect(screen.queryByText(/Power\sBI|Tableau|administrator/i)).toBeNull();
    expect(screen.queryByRole("heading", { name: "Andre verktøy" })).toBeNull();
    expect(screen.getByRole("button", { name: "Kopier adressen" })).toBeInTheDocument();
    cleanup();
    who.mockReturnValue({ username: "ola", role: "admin" });
    show(<Connect />);
    expect(await screen.findByText(/Som administrator slår du dem på i ingeniørvisningen, under Innstillinger \(Settings\)/)).toBeInTheDocument();
  });

  it("says on a phone that it is done on a computer, and where the numbers are in the meantime", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("coarse") && q.includes("hover: none"), addEventListener() {}, removeEventListener() {} }));
    serve(server());
    show(<Connect />);
    expect(await screen.findByText(/åpne et svar og trykk Last ned som Excel/)).toBeInTheDocument();
    expect(screen.queryByText(/Lim inn adressen/)).toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Slik gjøres det på datamaskinen" }));
    expect(screen.getByText("Lim inn adressen, og velg Grunnleggende.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Åpne i Power BI" })).toBeInTheDocument();
  });

  it("says when only this machine can connect", async () => {
    serve(server(connection({ encrypted: false, local_only: true })));
    show(<Connect />);
    expect(await screen.findByText(/kan bare koble til fra maskinen havn kjører på/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Åpne i Power BI" })).toBeEnabled();
  });

  it("says when the connection is not encrypted", async () => {
    serve(server(connection({ encrypted: false, tls: "off" })));
    show(<Connect />);
    expect(await screen.findByText("Forbindelsen til Power BI og Tableau er ikke kryptert. Bruk den bare på et nett du stoler på.")).toBeInTheDocument();
  });

  it("tells someone the server refuses that they have no access", async () => {
    serve(() => ({ status: 403, body: { detail: "This account can only use the simple view" } }));
    show(<Connect />);
    expect(await screen.findByRole("heading", { name: "Du mangler tilgang" })).toBeInTheDocument();
  });

  it("reads in English", async () => {
    serve(server(connection({ encrypted: false, local_only: true })));
    show(<Connect />, "en");
    expect(await screen.findByRole("heading", { name: /^Use the numbers in Power\sBI, Excel or Tableau$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open in Power BI" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open gold.outstanding in Tableau" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy the address" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy the username" })).toBeInTheDocument();
    expect(screen.getByText(/can only connect from the machine havn runs on/)).toBeInTheDocument();
  });
});
