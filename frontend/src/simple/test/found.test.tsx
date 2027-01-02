import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import postcss from "postcss";
import hoverOnly from "../../../hoverOnly";
import type { Finding } from "../../judge/why";
import { simple } from "../api";
import VoucherSheet from "../parts/VoucherSheet";
import type { FoundVouchers, HeldAgainst } from "../types";
import { show } from "./helpers";

const kr = { unit: "kr", adds: true };
const COLUMNS = [{ name: "posting_date", type: "DATE" }, { name: "account_number", type: "INTEGER" }, { name: "account_name", type: "VARCHAR" }, { name: "description", type: "VARCHAR" }, { name: "amount", type: "DECIMAL(18,2)", ...kr }];
const voucher = (number: string, day: string, text: string, lines: [number, string, number][], address: string | null = null) =>
  ({ number, day, address, table: { columns: COLUMNS, rows: lines.map(([a, name, v]) => [day, a, name, text, v]), row_count: lines.length, truncated: false } }) as unknown as FoundVouchers["vouchers"][number];
const HOLM = voucher("113-2026", "2026-04-01", "Holm april", [[6800, "Kontorrekvisita", 29800], [2400, "Leverandørgjeld", -29800]]);
const finding = (over: Partial<Finding> = {}): Finding => ({ title: "Different account than usual", why: ["The supplier's other bills are booked on another account."], flags: ["unusual_account:9-6800"], numbers: ["113-2026"], ...over });
const NOTHING: HeldAgainst = { lines: [], months: null, others: null };

const vouchers = vi.spyOn(simple, "vouchers");
const beside = vi.spyOn(simple, "beside");
beforeEach(() => {
  vouchers.mockReset().mockImplementation(async () => ({ more: false, source: "Tripletex", vouchers: [HOLM] }));
  beside.mockReset().mockResolvedValue(NOTHING);
});
afterEach(cleanup);
const open = (of: Finding, number: string | null = of.numbers[0] ?? null) => show(<VoucherSheet at={number === null ? null : { by: "voucher_number", value: number }} of={of} onClose={() => {}} />, "en");
const marked = () => [...document.querySelectorAll(".sv-statement > [data-marked]")].map((x) => x.textContent);

describe("a voucher that was flagged", () => {
  it("says why, points at the line, and shows the bills it is odd beside", async () => {
    const other = (n: number, account: number, name: string, text: string) => [`2026-0${n}-01`, `${n}-2026`, account, name, text, 29800];
    beside.mockResolvedValue({
      lines: [[6800, 6800]], months: null,
      others: { about: "supplier", table: { columns: [COLUMNS[0], { name: "voucher_number", type: "VARCHAR" }, ...COLUMNS.slice(1)], rows: [other(3, 6300, "Leie lokale", "Husleie 3"), ["2026-04-01", "113-2026", 6800, "Kontorrekvisita", "Holm april", 29800]] } },
    } as unknown as HeldAgainst);
    open(finding());
    expect(await screen.findByRole("heading", { name: "Bills from the same supplier" })).toBeTruthy();
    expect(screen.getByText("The supplier's other bills are booked on another account.")).toBeTruthy();
    expect(beside).toHaveBeenCalledWith(["unusual_account:9-6800"], "113-2026", "en");
    // Once among the bills, with the account that sets it apart, and once in the voucher itself.
    const [among, line] = marked();
    expect(among).toContain("Holm april1 Apr 2026, 113-2026, 6800 Kontorrekvisita");
    expect(line).toContain("Kontorrekvisita6800This is the line in question.");
    expect(marked()).toHaveLength(2);
  });

  it("shows the months where what is odd is that nothing was booked, with no voucher to open", async () => {
    beside.mockResolvedValue({ ...NOTHING, months: { account: "5000 Wages", at: ["2026-08-01"], unit: "kr", rows: [["2026-06-01", 240000], ["2026-07-01", 250000], ["2026-08-01", 0], ["2026-09-01", 490000]] } });
    open(finding({ title: "Cost missing", numbers: [], flags: ["cost_missing:5000-2026-08"] }));
    const months = within(await screen.findByRole("list", { name: "5000 Wages, month by month" })).getAllByRole("listitem");
    expect(months.map((m) => m.textContent)).toEqual(["240Jun", "250Jul", "0Aug", "490Sep"]);
    expect(months.map((m) => m.hasAttribute("data-on"))).toEqual([false, false, true, false]);
    expect(vouchers).not.toHaveBeenCalled();
    expect(screen.queryByText("No voucher in the ledger has this number.")).toBeNull();
  });

  it("says what a customer owed after each payment", async () => {
    beside.mockResolvedValue({
      lines: [[1500, 1500]], months: null,
      others: { about: "customer", table: { columns: [COLUMNS[0], { name: "voucher_number", type: "VARCHAR" }, ...COLUMNS.slice(1), { name: "balance", type: "DECIMAL(18,2)", unit: "kr" }],
        rows: [[100, 100], [-100, 0], [-40, -40]].map(([v, left], i) => [`2026-01-0${i + 1}`, `${i + 1}-2026`, 1500, "Kundefordringer", "Betaling", v, left]) } },
    } as unknown as HeldAgainst);
    open(finding({ numbers: ["3-2026"] }));
    await screen.findByRole("heading", { name: "The customer's invoices and payments" });
    const said = [...document.querySelectorAll(".sv-amount .sv-below")].map((x) => x.textContent?.replace(/\u00a0/g, " "));
    expect(said).toEqual(["Owes 100 kr", "Nothing owed", "Is 40 kr in credit"]);
  });

  it("puts two that look the same side by side, with what they do not share standing out", async () => {
    const lines: [number, string, number][] = [[4300, "Varer", 100], [2400, "Leverandørgjeld", -100]];
    const two = [voucher("1-2026", "2026-01-01", "Faktura 9", lines), voucher("7-2026", "2026-01-15", "Faktura 9", lines)];
    vouchers.mockImplementation(async (_, n) => ({ more: false, source: null, vouchers: two.filter((v) => v.number === n) }));
    open(finding({ title: "Same bill twice", numbers: ["1-2026", "7-2026"] }));
    expect(await screen.findByText("They are 14 days apart.")).toBeTruthy();
    expect([...document.querySelectorAll(".sv-pair [data-other] th")].map((x) => x.textContent)).toEqual(["Date"]);
    expect(screen.getByRole("heading", { name: "Both are booked like this" })).toBeTruthy();
  });

  it("stands without what it is odd beside when that cannot be read, and can be answered there", async () => {
    beside.mockRejectedValue(new Error("down"));
    const judge = vi.fn();
    open(finding({ judge }));
    expect(await screen.findByRole("heading", { name: /Voucher 113-2026/ })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Needs fixing" }));
    await waitFor(() => expect(judge).toHaveBeenCalledWith("wrong"));
  });

  it("holds the page under it still", async () => {
    const { unmount } = open(finding());
    await screen.findByRole("heading", { name: /Voucher 113-2026/ });
    expect(document.documentElement.classList.contains("sv-locked")).toBe(true);
    // jsdom lays nothing out, so there is nothing in the sheet to scroll.
    const at = { touches: [{ clientX: 9, clientY: 90 }] };
    fireEvent.touchStart(screen.getByRole("dialog"), at);
    expect(fireEvent.touchMove(screen.getByRole("dialog"), { touches: [{ clientX: 9, clientY: 20 }] })).toBe(false);
    unmount();
    expect(document.documentElement.classList.contains("sv-locked")).toBe(false);
  });
});

it("nothing lights up under a finger: hover is for what can hover", async () => {
  const css = (await postcss([hoverOnly()]).process(".a:hover, .b { color: red } .c:is(:hover, :active) { color: blue } .d { color: green }", { from: undefined })).css.replace(/\s+/g, " ").replace(/\} \}/g, "}}");
  expect(css).toContain("@media (hover: hover) {.a:hover { color: red }}");
  expect(css).toContain(".b { color: red }");
  expect(css).toContain(".c:is(:not(*), :active) { color: blue }");
  expect(css.match(/:hover/g)).toHaveLength(2);
});
