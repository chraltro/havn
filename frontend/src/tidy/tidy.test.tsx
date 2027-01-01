import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Step } from "../simple/types";
import type { Group, Merge, Tidy } from "./api";
import { telling, together } from "./say";
import TidyPanel from "./TidyPanel";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../api", async (real) => ({ ...(await real<object>()), request: api.request }));

const model = (name: string, rows: number, uses: string[] = []) => ({
  name, rows, about: `About ${name}`, key: ["id"], columns: 3, readers: [`gold.${name.slice(7)}_read`], uses: uses.map((u) => ({ kind: "answer", name: u, id: u.toLowerCase() })),
});
const GROUP: Group = {
  id: "silver.bill+silver.unpaid", models: [model("silver.bill", 1200, ["Billed"]), model("silver.unpaid", 131, ["Owed"])],
  pairs: [{ models: ["silver.bill", "silver.unpaid"], both: 131, only: { "silver.bill": 1069, "silver.unpaid": 0 }, differ: { amount: 2 } }],
  conditions: [{ id: "c1", sql: "status = 'open'", in: ["silver.unpaid"], can_change: true }],
  own_rules: [], apart: null, session: null,
};
const FOUND: Tidy = { groups: [GROUP], unused: [], all_seen: true, compared: 4, unclear: [], sessions: [], can_merge: true, who: "Claude" };
const MERGE: Merge = {
  shared: "silver.bill", members: ["silver.bill", "silver.unpaid"], gone: ["silver.unpaid"], kept: {}, compared: 5, answers: ["owed"],
  uses: [{ kind: "answer", name: "Owed", id: "owed" }], rule: null, moved: [], change_set: "cs1",
};
const step = (state: string, more: Partial<Step> = {}, merge: Partial<Merge> | null = {}): Step => ({
  id: `s-${state}`, state, component: "message", title: "", body: null, props: merge ? { merge: { ...MERGE, ...merge } } : { tasks: [{ id: "w", label: "Writing the new model", status: "running" }] },
  actions: [], free_text: { enabled: false, placeholder: null }, progress: null, pending: false, poll_ms: 5, error: null, ...more,
});
const press = (id: string, label: string, kind: "primary" | "quiet" = "primary") => ({ id, label, kind });
const PROPOSAL = step("proposal", { actions: [press("apply", "Merge"), press("discard", "Discard", "quiet")] });
const DONE = step("done", { actions: [press("close", "Close"), press("undo", "Undo", "quiet")] });

let found: Tidy;
let steps: Step[];
let answers: Record<string, Step>;
const sent = () => api.request.mock.calls.filter(([, o]) => o?.method).map(([path, o]) => [path, o.body && JSON.parse(o.body)]);
const session = (now: Step) => ({ session: { id: "ws1" }, step: now });

beforeEach(() => {
  found = FOUND;
  steps = [];
  answers = {};
  api.request.mockReset();
  api.request.mockImplementation(async (path: string, options?: { method?: string; body?: string }) => {
    if (path === "/tidy") return found;
    if (path === "/tidy/merge") {
      found = { ...found, groups: found.groups.map((g) => ({ ...g, session: { id: "ws1", state: "writing" } })) };
      return session(step("writing", { pending: true }, null));
    }
    if (path === "/wizard/sessions/ws1") return session(steps.length > 1 ? steps.shift()! : steps[0]);
    if (path.endsWith("/answer")) return session(answers[JSON.parse(options!.body!).action]);
    if (path.endsWith("/cancel")) {
      found = FOUND;
      return session(step("cancelled"));
    }
    return {};
  });
});
afterEach(cleanup);

describe("what is found", () => {
  it("says how the rows go together, who reads them and what differs", async () => {
    render(<TidyPanel locale="en" />);
    const group = await screen.findByRole("region", { name: "silver.bill and silver.unpaid" });
    expect(group.textContent).toContain("Every row in silver.unpaid is in silver.bill too. amount is different in 2 rows.");
    expect(group.textContent).toContain("1,200");
    expect(within(group).getByText("Owed")).toBeTruthy();
    expect(within(group).getByText("status = 'open'")).toBeTruthy();
  });

  it("says each thing once when a third model holds two of them", () => {
    const pair = (a: string, b: string, both: number, x: number, y: number) => ({ models: [a, b] as [string, string], both, only: { [a]: x, [b]: y }, differ: {} });
    const pairs = [pair("all", "some", 5, 5, 0), pair("few", "all", 3, 0, 7), pair("few", "some", 1, 2, 4)];
    expect(telling(pairs)).toEqual(pairs.slice(0, 2));
    expect(together("en", pairs[1])).toBe("Every row in few is in all too.");
    expect(together("nb", pairs[2])).toBe("1 rad finnes i både few og some. 2 finnes bare i few, og 4 bare i some.");
    // The same rows in all three: nothing is said about none of them.
    const same = [pair("a", "b", 5, 0, 0), pair("a", "c", 5, 0, 0), pair("b", "c", 5, 0, 0)];
    expect(telling(same)).toEqual(same);
    expect(together("en", same[0])).toBe("a and b have the same rows.");
  });

  it("offers no merge without a language model, or when a model has rules of its own", async () => {
    found = { ...FOUND, can_merge: false, all_seen: false };
    const { unmount } = render(<TidyPanel locale="en" />);
    await screen.findByText(/No language model is connected/);
    expect(screen.queryByRole("button", { name: "Suggest a merge" })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText(/did not have time/)).toBeTruthy();
    unmount();
    found = { ...FOUND, groups: [{ ...GROUP, own_rules: ["silver.bill"] }] };
    render(<TidyPanel locale="en" />);
    await screen.findByText(/silver.bill has access rules of its own/);
    expect(screen.queryByRole("button", { name: "Suggest a merge" })).toBeNull();
  });

  it("says so when there is nothing to do, and when it cannot be read", async () => {
    found = { ...FOUND, groups: [] };
    const { unmount } = render(<TidyPanel locale="nb" />);
    await screen.findByText(/det er ingenting å slå sammen/);
    unmount();
    api.request.mockRejectedValue(new Error("Error (403): Permission denied: requires write"));
    render(<TidyPanel locale="nb" />);
    expect((await screen.findByRole("alert")).textContent).toBe("Brukeren din har ikke lov til dette.");
  });

  it("keeps models apart, and takes them back", async () => {
    const user = userEvent.setup();
    render(<TidyPanel locale="en" />);
    const button = await screen.findByRole("button", { name: "Keep them apart" });
    found = { ...FOUND, groups: [{ ...GROUP, apart: { by: "kari", at: "2026-12-31" } }] };
    await user.click(button);
    await user.click(await screen.findByText("Kept apart (1)"));
    await user.click(screen.getByRole("button", { name: "Bring back" }));
    expect(sent()).toEqual([["/tidy/apart", { group: GROUP.id, apart: true }], ["/tidy/apart", { group: GROUP.id, apart: false }]]);
  });

  it("asks before a model nobody reads is deleted", async () => {
    const user = userEvent.setup();
    found = { ...FOUND, groups: [], unused: [{ name: "gold.old", about: "", rows: 1 }, { name: "gold.new", about: "", rows: null }] };
    const built = vi.fn();
    render(<TidyPanel locale="en" onBuilt={built} />);
    await screen.findByText("1 row");
    expect(screen.getByText("not built")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Remove gold.old" }));
    expect(document.activeElement!.textContent).toBe("Keep");
    expect(sent()).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(sent()).toEqual([["/tidy/remove", { model: "gold.old" }]]);
    expect(built).toHaveBeenCalledTimes(1);
  });
});

describe("a merge", () => {
  it("is asked for with what was decided, followed, approved and undone", async () => {
    const user = userEvent.setup();
    steps = [step("writing", { pending: true }, null), step("proposal", { actions: PROPOSAL.actions }, { moved: [{ model: "gold.read", rows_before: 1200, rows_after: 131 }], rule: "Only open bills count.", kept: { "silver.unpaid": "dashboard" } })];
    const built = vi.fn();
    render(<TidyPanel locale="en" onBuilt={built} />);
    await user.selectOptions(await screen.findByRole("combobox"), "to all the models");
    await user.click(screen.getByRole("button", { name: "Suggest a merge" }));
    expect(sent()[0]).toEqual(["/tidy/merge", { models: ["silver.bill", "silver.unpaid"], choices: { c1: "everywhere" }, locale: "en" }]);
    await screen.findByText("gold.read: 1,200 rows become 131");
    expect(screen.getByText(/Apart from what you decided, every row is the same/)).toBeTruthy();
    expect(screen.getByText(/new model afterwards: Owed/)).toBeTruthy();
    expect(screen.getByText("silver.unpaid stays as a view, because a dashboard reads it.")).toBeTruthy();
    // The rule is for when the merge is there.
    expect(screen.queryByText("Only open bills count.")).toBeNull();

    answers = { apply: { ...DONE, props: { merge: { ...MERGE, rule: "Only open bills count." } } }, undo: step("undone") };
    steps = [answers.apply];
    found = { ...FOUND, groups: [], sessions: [{ id: "ws1", state: "done" }] };
    await user.click(screen.getByRole("button", { name: "Merge" }));
    await user.click(await screen.findByRole("button", { name: "Add the rule" }));
    await screen.findByText(/The rule is added/);
    // The tables beside the page, and the count over it, are other ones now. So they are when it is undone.
    expect(built).toHaveBeenCalledTimes(1);
    expect(sent()[sent().length - 1]).toEqual(["/simple/notes?locale=en", { whose: "everyone", text: "Only open bills count." }]);
    found = FOUND;
    await user.click(screen.getByRole("button", { name: "Undo" }));
    await screen.findByRole("button", { name: "Suggest a merge" });
    expect(built).toHaveBeenCalledTimes(2);
  });

  it("remembers that the rule was added when the list is read again after it", async () => {
    const user = userEvent.setup();
    found = { ...FOUND, groups: [{ ...GROUP, session: { id: "ws1", state: "proposal" } }] };
    steps = [PROPOSAL];
    const works = api.request.getMockImplementation()!;
    render(<TidyPanel locale="en" />);
    await screen.findByRole("button", { name: "Merge" });
    answers = { apply: { ...DONE, props: { merge: { ...MERGE, rule: "Only open bills count." } } } };
    steps = [answers.apply];
    let read = () => {};
    api.request.mockImplementation(async (path: string, o?: object) => {
      if (path.startsWith("/tidy") && !path.startsWith("/tidy/")) {
        await new Promise<void>((go) => { read = go; });
        return { ...FOUND, groups: [], sessions: [{ id: "ws1", state: "done" }] };
      }
      return works(path, o);
    });
    await user.click(screen.getByRole("button", { name: "Merge" }));
    await user.click(await screen.findByRole("button", { name: "Add the rule" }));
    await screen.findByText(/The rule is added/);
    read();
    await screen.findByText(/there is nothing to merge/);
    await screen.findByText(/The rule is added/);
    expect(screen.queryByRole("button", { name: "Add the rule" })).toBeNull();
  });

  it("says what was wrong, and can be tried again or closed", async () => {
    const user = userEvent.setup();
    found = { ...FOUND, groups: [{ ...GROUP, session: { id: "ws1", state: "problem" } }] };
    steps = [step("problem", { props: { tone: "problem", text: "Something", details: "silver.unpaid came out different." }, actions: [press("retry", "Try again"), { ...press("engineer", "Engineer view", "quiet"), href: "/" }] })];
    render(<TidyPanel locale="en" />);
    expect((await screen.findByRole("alert")).textContent).toBe("silver.unpaid came out different.");
    expect(screen.queryByRole("button", { name: "Engineer view" })).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Close" }));
    await screen.findByRole("button", { name: "Suggest a merge" });
  });

  it("goes on being followed when the network is gone for a moment", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    found = { ...FOUND, groups: [{ ...GROUP, session: { id: "ws1", state: "writing" } }] };
    steps = [PROPOSAL];
    const works = api.request.getMockImplementation()!;
    let first = true;
    api.request.mockImplementation(async (path: string, o?: object) => {
      if (path === "/wizard/sessions/ws1" && first) {
        first = false;
        throw new Error("Network error: Unable to reach the server.");
      }
      return works(path, o);
    });
    render(<TidyPanel locale="en" />);
    await screen.findByRole("alert");
    await vi.advanceTimersByTimeAsync(3100);
    await waitFor(() => expect(screen.getByRole("button", { name: "Merge" })).toBeTruthy());
    expect(screen.queryByRole("alert")).toBeNull();
    vi.useRealTimers();
  });
});
