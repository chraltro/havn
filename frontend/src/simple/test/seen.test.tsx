import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, configure, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Dashboard from "../pages/Dashboard";
import Dashboards from "../pages/Dashboards";
import type { Dashboard as DashboardData } from "../dashboards";
import { dashboardKey, readAhead } from "../dashboards";
import { seen } from "../seen";
import { serve, show } from "./helpers";
import recorded from "./dashboard.json";

const ID = recorded.dashboard.id;
const AT = `/simple/dashboards/${ID}`;
const board = (): DashboardData => structuredClone(recorded.dashboard) as unknown as DashboardData;
/** The dashboard as the server gives it for a period: the first tile's number tells them apart. */
const inPeriod = (id: string, value: number): DashboardData => {
  const d = board();
  return { ...d, period: { ...d.period, id }, tiles: d.tiles.map((x, i) => (i ? x : { ...x, value })) };
};
const VALUES: Record<string, number> = { last12: 1111, this_year: 2222, last_year: 3333, all: 4444 };
const figure = () => (document.querySelector("article")?.textContent ?? "").replace(/[\u00a0\u202f\s]/g, "");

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

/** Answers each period with its own number; `hold` keeps the named period's answer back until released. */
function periods(hold?: string) {
  let release: () => void = () => {};
  const held = new Promise<void>((done) => (release = done));
  const calls = serve(async (at) => {
    if (!at.startsWith(`GET ${AT}`)) return { body: { dashboards: [], front: null, answers: [], can: { change: false, build: false } } };
    const period = new URLSearchParams(at.split("?")[1]).get("period") ?? "last12";
    if (period === hold) await held;
    return { body: inPeriod(period, VALUES[period] ?? 9999) };
  });
  const asked = (period: string) => calls.filter((c) => c.at.includes(`period=${period}`)).length;
  return { calls, asked, release };
}

describe("what the pages have read", () => {
  it("reads the other usual periods behind the one on the screen", async () => {
    const { asked } = periods();
    show(<Dashboard id={ID} />);
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(["this_year", "last_year", "all"].map(asked)).toEqual([1, 1, 1]));
    // The one on the screen is not asked for twice.
    expect(asked("last12")).toBe(0);
    expect(seen.has(dashboardKey(ID, "last12", "nb"))).toBe(true);
  });

  it("shows a period it has read at once, before the server has answered again", async () => {
    const { asked, release } = periods();
    show(<Dashboard id={ID} />);
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(asked("all")).toBe(1));
    expect(figure()).toContain("1111");

    // From here on the server is slow, and the page does not wait for it.
    vi.unstubAllGlobals();
    const slow = periods("this_year");
    await userEvent.setup().click(screen.getByRole("button", { name: "I år" }));
    await waitFor(() => expect(figure()).toContain("2222"));
    expect(slow.asked("this_year")).toBe(1);
    slow.release();
    release();
  });

  it("takes a newer answer from the server over what it had", async () => {
    seen.put(dashboardKey(ID, null, "nb"), inPeriod("last12", 5555));
    periods();
    show(<Dashboard id={ID} />);
    expect(figure()).toContain("5555");
    await waitFor(() => expect(figure()).toContain("1111"));
  });

  it("keeps a page for the next visit and drops everything when asked", async () => {
    const calls = serve(() => ({
      body: { dashboards: [{ id: "a", title: "Salg", updated_at: null, answers: [], contents: [] }], front: null, answers: [],
              can: { change: false, build: false } },
    }));
    const first = show(<Dashboards />);
    await screen.findByText("Salg");
    first.unmount();
    show(<Dashboards />);
    // There before the second answer is.
    expect(screen.getByText("Salg")).toBeInTheDocument();
    await waitFor(() => expect(calls).toHaveLength(2));
    seen.forget();
    cleanup();
    show(<Dashboards />);
    expect(screen.queryByText("Salg")).toBeNull();
    await screen.findByText("Salg");
  });

  it("stops reading ahead when the page is left", async () => {
    const { calls } = periods();
    const stop = readAhead(inPeriod("last12", 1), "nb");
    stop();
    await new Promise((done) => setTimeout(done, 500));
    expect(calls).toHaveLength(0);
  });
});
