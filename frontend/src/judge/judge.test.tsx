import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import JudgePanel from "./JudgePanel";
import type { JudgeRows } from "./api";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../api", async (real) => ({ ...(await real<object>()), request: api.request }));

const row = (flag: string, kind: string, day: string, about: string, amount: string, more = {}) =>
  ({ flag, cells: [flag, kind, day, about, amount], open: true, judgement: null, was: null, rule: null, ...more });
const LIST: JudgeRows = {
  model: "gold.odd", about: "Odd postings", can_judge: true, key: "flag_id", judged_on: ["amount"], truncated: false,
  columns: [{ name: "flag_id", type: "VARCHAR" }, { name: "kind", type: "VARCHAR" }, { name: "day", type: "DATE" }, { name: "about", type: "VARCHAR" }, { name: "amount", type: "DECIMAL(18,2)", unit: "kr" }],
  rows: [
    row("a", "cost_missing", "2025-06-01", "5000 Wages", "90000.00"),
    row("b", "cost_missing", "2024-06-01", "5000 Wages", "90000.00"),
    row("c", "cost_missing", "2025-09-01", "5000 Wages", "90000.00"),
    row("d", "same_bill", "2025-07-03", "Rent", "12.50", { was: "10.00", judgement: { answer: "fine", reason: "Agreed", by: "kari", at: "2025-07-04T10:00:00" } }),
    row("e", "same_bill", "2025-01-03", "Fuel", "12.50", { open: false, judgement: { answer: "wrong", reason: "Paid twice", by: "kari", at: "2025-07-04T10:00:00" } }),
    row("f", "same_bill", "2025-01-02", "Milk", "7.00", { open: false, rule: { reason: "Known", by: "ola", since: "2025-07-04", when: "about = 'Milk'" } }),
  ],
};
let list = LIST;
const sent = () => api.request.mock.calls.filter(([, o]) => o?.method).map(([path, o]) => [o.method, path, o.body && JSON.parse(o.body)]);
const lineOf = (text: string) => screen.getAllByText(text)[0].closest("tbody")!;

beforeEach(() => {
  list = LIST;
  api.request.mockReset();
  api.request.mockImplementation(async (path: string) => (path === "/judgements" ? [{ model: "gold.odd", about: "Odd postings", open: 4, rows: 6 }] : list));
});
afterEach(cleanup);

describe("rows are gone through", () => {
  it("newest first, in words, with what was said before a row changed", async () => {
    render(<JudgePanel locale="en" />);
    await screen.findByText("Waiting (4)");
    expect([...document.querySelectorAll("tbody")].map((b) => b.querySelector("[data-day]")!.textContent)).toEqual(["1 Sept 2025", "3 Jul 2025", "1 Jun 2025", "1 Jun 2024"]);
    expect(screen.getAllByText("Cost missing")).toHaveLength(3);
    expect(screen.getByRole("columnheader", { name: "Amount (kr)" })).toBeTruthy();
    expect(lineOf("Rent").textContent).toContain("Was fine when amount was 10.00\u00a0krAgreed");
    expect(screen.queryByText("flag_id")).toBeNull();
  });

  it("one by one, with a reason for what is fine", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(<JudgePanel locale="en" onChanged={changed} />);
    await screen.findByText("Waiting (4)");
    await user.click(within(lineOf("Rent")).getByRole("button", { name: "It is fine" }));
    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
    await user.type(screen.getByLabelText("Why is it fine?"), " Two months {Enter}");
    expect(sent()).toEqual([["POST", "/judgements/gold.odd", { flags: ["d"], answer: "fine", reason: "Two months" }]]);
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(screen.queryByLabelText("Why is it fine?")).toBeNull();
    // What has to be fixed needs no reason.
    await user.click(within(lineOf("Rent")).getByRole("button", { name: "Needs fixing" }));
    expect(screen.queryByLabelText("Say it of every row like it, new ones too")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(sent()[1][2]).toEqual({ flags: ["d"], answer: "wrong", reason: "" });
  });

  it("for every row like one, which says how many that is", async () => {
    const user = userEvent.setup();
    render(<JudgePanel locale="nb" />);
    await screen.findByText("Venter (4)");
    await user.click(within(screen.getByText("1. juni 2025").closest("tbody")!).getByRole("button", { name: "I orden" }));
    await user.type(screen.getByLabelText("Hvorfor er det i orden?"), "Feriepenger");
    await user.click(screen.getByLabelText("Gjelder alle rader som ligner, også nye"));
    expect(screen.getByText("Gjelder 3 rader som venter nå.")).toBeTruthy();
    await user.click(screen.getByLabelText("Samme måned hvert år (juni)"));
    expect(screen.getByText("Gjelder 2 rader som venter nå.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Lagre" }));
    expect(sent()).toEqual([["POST", "/judgements/gold.odd/rules", { flag: "a", same: ["kind", "about"], month_of: "day", reason: "Feriepenger" }]]);
  });

  it("several at once", async () => {
    const user = userEvent.setup();
    render(<JudgePanel locale="en" />);
    await user.click(await screen.findByRole("checkbox", { name: "Choose all" }));
    const bar = screen.getByText("4 rows chosen").parentElement!;
    await user.click(within(bar).getByRole("button", { name: "It is fine" }));
    expect(screen.queryByLabelText("Say it of every row like it, new ones too")).toBeNull();
    await user.type(within(bar).getByLabelText("Why is it fine?"), "Seen{Enter}");
    expect(sent()[0][2]).toEqual({ flags: ["c", "d", "a", "b"], answer: "fine", reason: "Seen" });
  });

  it("and what was said can be taken back, for one row or for all a reason covers", async () => {
    const user = userEvent.setup();
    render(<JudgePanel locale="en" />);
    await user.click(await screen.findByRole("tab", { name: "Judged (2)" }));
    expect(lineOf("Milk").textContent).toContain("Said of every row like it. ola, 4 Jul 2025");
    await user.click(within(lineOf("Fuel")).getByRole("button", { name: "Open again" }));
    await user.click(within(lineOf("Milk")).getByRole("button", { name: "Open again" }));
    expect(sent().map(([how, path]) => `${how} ${path}`)).toEqual(["POST /judgements/gold.odd", "DELETE /judgements/gold.odd/rules?when=about+%3D+%27Milk%27"]);
  });

  it("somebody who only reads gets no buttons, and a rule that does not fit is told", async () => {
    list = { ...LIST, can_judge: false };
    const { unmount } = render(<JudgePanel locale="en" />);
    await screen.findByText("Waiting (4)");
    expect(screen.queryByRole("button", { name: "It is fine" })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    unmount();
    api.request.mockImplementation(async (path: string) => {
      if (path === "/judgements") return [{ model: "gold.odd", about: "", open: null, rows: null, problem: "x" }];
      throw new Error("Rule 1 in rules.yml has no `when`");
    });
    render(<JudgePanel locale="en" />);
    expect((await screen.findByRole("alert")).textContent).toContain("Rule 1 in rules.yml");
  });

  it("with what the language model says of them, and a person who agrees", async () => {
    const user = userEvent.setup();
    const advice = (answer: "fine" | "ask", text: string) => ({ advice: { answer, by: "Claude", text, reason: text } });
    list = { ...LIST, asks: { who: "Claude", rows: 1, after_loads: false }, rows: LIST.rows.map((r) => ({ ...r, ...({ a: advice("fine", "Holiday pay came in June."), c: advice("fine", "Entered in October."), b: advice("ask", "Check June.") } as Record<string, object>)[r.flag] })) };
    render(<JudgePanel locale="en" />);
    await screen.findByText("Waiting (4)");
    // Those somebody has to look at come first.
    expect([...document.querySelectorAll("tbody")].map((b) => b.querySelector("[data-day]")!.textContent)).toEqual(["3 Jul 2025", "1 Jun 2024", "1 Sept 2025", "1 Jun 2025"]);
    expect(screen.getByText("Check June.").closest("div")!.textContent).toBe("Check thisCheck June.");
    expect(screen.getByRole("button", { name: "Have Claude look into 1 new row" })).toBeTruthy();
    await user.click(within(lineOf("1 Jun 2025")).getByRole("button", { name: "It is fine" }));
    expect((screen.getByLabelText("Why is it fine?") as HTMLInputElement).value).toBe("Holiday pay came in June.");
    await user.click(screen.getByRole("button", { name: "Accept all 2" }));
    expect(sent()).toEqual([["POST", "/judgements/gold.odd", { flags: ["c", "a"], answer: "advised", reason: "" }]]);
    const tick = screen.getByLabelText("Have Claude look into new rows after every scheduled load") as HTMLInputElement;
    await user.click(tick);
    expect(tick.checked).toBe(true);
    expect(sent()[1]).toEqual(["PUT", "/judgements/gold.odd/after-loads", { on: true }]);
  });

  it("and asks it to look when there is a new one", async () => {
    const user = userEvent.setup();
    list = { ...LIST, asks: { who: null, rows: 4, after_loads: true } };
    render(<JudgePanel locale="nb" />);
    await user.click(await screen.findByRole("button", { name: "La språkmodellen se på 4 rader" }));
    expect(sent()).toEqual([["POST", "/wizard/sessions", { kind: "look_through", locale: "nb", source: "gold.odd" }]]);
  });
});
