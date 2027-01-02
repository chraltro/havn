import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { simple } from "../api";
import { LocaleContext } from "../context";
import Cash from "../pages/Cash";
import type { Cash as Data, CashWeek, MatchRows } from "../sourceTypes";
import { seen } from "../seen";
import { typedAmount } from "../typedAmount";

const none = { columns: [], rows: [], row_count: 0, truncated: false, sum: 0 } as unknown as MatchRows;
const day = (n: number) => new Date(Date.UTC(2027, 0, 4 + n)).toISOString().slice(0, 10);
const week = (n: number, balance: number): CashWeek => ({
  start: day(7 * n),
  end: day(7 * n + 6),
  balance,
  in: 5000,
  out: -2000,
  lines: [{ label: "Lønn", how: "Som samme måned i fjor", amount: -2000 }],
  invoices: none,
});
const given: Data = {
  problem: null,
  can_change: true,
  start: "2027-01-03",
  balance: 100_000,
  old: false,
  unit: "kr",
  weeks: Array.from({ length: 13 }, (_, n) => week(n, n === 3 ? 20_000 : 90_000)),
  lowest: { balance: 20_000, start: day(21), end: day(27), miss: 15_000 },
  misses: [{ weeks: 13, amount: 30_000, times: 9 }],
  given_up: none,
  own: [],
};

const show = async (data: Partial<Data> = {}) => {
  vi.spyOn(simple, "cash").mockResolvedValue({ ...given, ...data });
  render(
    <LocaleContext value="nb">
      <Cash />
    </LocaleContext>,
  );
  await screen.findByRole("heading", { level: 1 });
};
const plain = () => document.body.textContent!.replace(/[\u00a0\u202f]/g, " ");

beforeEach(() => {
  sessionStorage.clear();
  // What the test before this one read would else be shown first.
  seen.forget();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("says the lowest week first, and how far off it usually is", async () => {
  await show();
  expect(plain()).toContain("omtrent 20 000 kr");
  expect(plain()).not.toContain("det kan også bli minus");
  expect(plain()).toContain("bommet den med mer enn 30 000 kr etter 13 uker");
});

it("warns when the usual miss is more than what is left", async () => {
  await show({ lowest: { ...given.lowest, miss: 25_000 } });
  await waitFor(() => expect(plain()).toContain("bommer vanligvis med 25 000 kr så langt fram, så det kan også bli minus"));
});

it("says that there is too little when it goes below zero", async () => {
  await show({ lowest: { ...given.lowest, balance: -4000 } });
  expect(plain()).toContain("Det ser ut til å mangle penger");
});

it("opens what a week is made of", async () => {
  await show();
  fireEvent.click(screen.getAllByRole("button", { name: /januar|jan/ })[0]);
  const sheet = await screen.findByRole("dialog");
  expect(within(sheet).getByText("Som samme måned i fjor")).toBeTruthy();
  fireEvent.click(within(sheet).getByRole("button", { name: "Lukk" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("adds what the books do not know of as money out", async () => {
  await show();
  const own = [{ id: "c1", day: "2027-02-01", amount: -250_000, text: "Varebil", created_by: "Kari" }];
  const add = vi.spyOn(simple, "addCashLine").mockResolvedValue({ ...given, own });
  fireEvent.click(screen.getByRole("button", { name: "Legg til noe regnskapet ikke vet om" }));
  fireEvent.click(screen.getByRole("button", { name: "Legg til" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(add).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Hva er det?"), { target: { value: "Varebil" } });
  fireEvent.change(screen.getByLabelText("Beløp"), { target: { value: "250 000" } });
  fireEvent.change(screen.getByLabelText("Dag"), { target: { value: "2027-02-01" } });
  fireEvent.click(screen.getByRole("button", { name: "Legg til" }));
  await screen.findByRole("heading", { name: "Lagt til av dere" });
  expect(add).toHaveBeenCalledWith({ text: "Varebil", day: "2027-02-01", amount: -250_000 }, "nb");
});

it("has nothing to add with for somebody who only reads", async () => {
  await show({ can_change: false, own: [{ id: "c1", day: "2027-02-01", amount: 5, text: "Gave", created_by: "Kari" }] });
  expect(screen.queryByRole("button", { name: /Legg til/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /Fjern/ })).toBeNull();
});

it("says why there is nothing to show", async () => {
  await show({ problem: "too_short" });
  expect(plain()).toContain("minst tre måneder");
});

it.each([
  ["250 000", 250_000],
  ["250.000,50", 250_000.5],
  ["250,000.50", 250_000.5],
  ["kr 1 200,-", 1200],
  ["12,5", 12.5],
  ["1.200.50", null],
  ["12.34.56", null],
  ["tusen", null],
  ["", null],
])("reads %s as an amount", (text, value) => expect(typedAmount(text)).toBe(value));
