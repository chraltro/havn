import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Matching from "../pages/Matching";
import { matchRoute } from "../route";
import type { Matching as Data, MatchRows } from "../sourceTypes";
import { serve, show, type Handler } from "./helpers";

const rows = (sum: number, ...lines: any[][]): MatchRows =>
  ({
    columns: [
      { name: "day", type: "DATE", label: "Dato" },
      { name: "text", type: "VARCHAR", label: "Tekst" },
      { name: "voucher_number", type: "VARCHAR", label: "Bilag" },
      { name: "amount", type: "DECIMAL(18,2)", label: "Beløp", adds: true },
    ],
    rows: lines, row_count: lines.length, truncated: false, sum,
  }) as MatchRows;
const data = (over: object = {}, result: object = {}): Data => ({
  lists: [
    { id: "books", label: "Regnskapet, konto 1920 Bank" },
    { id: "bank", label: "Kontoutskrift" },
    { id: "shop", label: "Utbetalinger" },
  ],
  left: "books", right: "bank", months: ["2026-12", "2026-11"], month: "2026-12", gone: false, problem: null,
  result: {
    left: 1000, right: 800, difference: 200, turned: false, matched: 41, unit: "kr",
    missing: { left: "Mangler på konto 1920", right: "Mangler i Kontoutskrift" },
    only_left: rows(150, ["2026-12-02", "Innbetaling", "3510", 150]),
    only_right: rows(-50, ["2026-12-30", "Gebyr", null, -50]),
    later: rows(0), uneven: rows(0), ends: { right: "2026-12-20" }, ...result,
  },
  ...over,
});

async function open(handler: Handler, asked = { left: "", right: "", month: "" }) {
  const calls = serve(handler);
  await act(async () => void show(<Matching {...asked} />));
  return { calls, user: userEvent.setup() };
}

beforeEach(() => {
  window.scrollTo = vi.fn() as any;
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("two lists held against each other", () => {
  it("says how far apart they are, and what the difference is made of", async () => {
    await open(() => ({ body: data() }));
    expect(await screen.findByText(/Listene er 200,00 kr fra hverandre i desember 2026/)).toBeInTheDocument();
    expect(screen.getByText(/Kontoutskrift har ingenting etter 20\. des/)).toBeInTheDocument();
    const sums = screen.getByText("Forskjell").closest("ul")!;
    const said = within(sums).getAllByRole("listitem").map((x) => x.textContent!.replace(/\s/g, " "));
    expect(said.slice(2)).toEqual([
      "Forskjell200,00 kr", "Mangler i Kontoutskrift1 linje150,00 kr", "Mangler på konto 19201 linje50,00 kr",
    ]);
  });

  it("says that they agree, also when lines on each side even out", async () => {
    await open(() => ({ body: data({}, { difference: 0, only_left: rows(0), only_right: rows(0), ends: {} }) }));
    expect(await screen.findByText("Listene stemmer i desember 2026.")).toBeInTheDocument();
    cleanup();
    await open(() => ({ body: data({}, { difference: 0 }) }));
    expect(await screen.findByText(/Summene er like i desember 2026, men/)).toBeInTheDocument();
  });

  it("lets the lists change places, and keeps the choices when two cannot be compared", async () => {
    const { user } = await open(() => ({ body: data() }));
    await user.selectOptions(await screen.findByLabelText("Liste"), "bank");
    expect(matchRoute(window.location.pathname, window.location.search)).toEqual(
      { page: "matching", left: "bank", right: "books", month: "2026-12" },
    );
    cleanup();
    await open(() => ({ body: data({ problem: "too_many", result: null }) }));
    expect(await screen.findByText(/^Det er for mange linjer i desember 2026 til å/)).toBeInTheDocument();
    expect(screen.getByLabelText("Sammenlignes med")).toHaveValue("bank");
  });

  it("opens on the lists from the last visit", async () => {
    await open(() => ({ body: data({ right: "shop" }) }));
    await screen.findByText("Forskjell");
    cleanup();
    const { calls } = await open(() => ({ body: data() }));
    await screen.findByText("Forskjell");
    expect(calls[0].at).toContain("left=books&right=shop");
  });

  it("leaves the other list to be chosen when none of them is about the same money", async () => {
    await open(() => ({ body: data({ right: null, result: null, months: [], month: null }) }));
    expect(await screen.findByText(/^Velg listen som skal holdes opp mot/)).toBeInTheDocument();
    expect(screen.getAllByRole("combobox")).toHaveLength(2);
  });

  it("says what is needed when there is only one list", async () => {
    await open(() => ({ body: data({ lists: data().lists.slice(0, 1), right: null, result: null, months: [], month: null }) }));
    expect(await screen.findByText(/Det trengs to lister med dato og beløp/)).toBeInTheDocument();
  });
});
