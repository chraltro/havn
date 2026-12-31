import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Dashboard from "../pages/Dashboard";
import Dashboards from "../pages/Dashboards";
import type { Dashboard as DashboardData } from "../dashboards";
import { dashboardKey, readAhead, rememberFront } from "../dashboards";
import { readFirstPage, readPage } from "../early";
import Link from "../parts/Link";
import { navigate, readBefore, useRoute } from "../route";
import { seen } from "../seen";
import { api } from "../../api";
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
  }, hold !== undefined);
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
    await waitFor(() => expect(seen.has(dashboardKey(ID, "this_year", "nb"))).toBe(true));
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
    periods();
    seen.put(dashboardKey(ID, null, "nb"), inPeriod("last12", 5555));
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

  describe("on the way to another page", () => {
    const answered = (gate?: Promise<unknown>) =>
      serve(async (at) => {
        if (at.startsWith("GET /simple/dashboards?")) await gate;
        return at === "GET /simple/exports" ? { body: { exports: [], can: { ask: false } } } : { body: { dashboards: [{ id: ID, title: "Salg", answers: [], contents: [] }], front: ID, answers: [], can: { change: false, build: false } } };
      });
    const Where = () => <p>{useRoute().page}</p>;
    let stop = () => {};
    afterEach(() => {
      stop();
      window.history.replaceState(null, "", "/");
    });

    it("keeps the page that is left until the next one has its data, and asks once", async () => {
      let go = () => {};
      const calls = answered(new Promise<void>((done) => (go = done)));
      window.history.replaceState(null, "", "/simple/exports");
      stop = readBefore((url) => readPage(url, "nb"));
      show(<><Where /><Link href="/simple/d">Dashbord</Link></>);
      const link = screen.getByRole("link", { name: "Dashbord" });
      fireEvent.pointerEnter(link);
      expect(calls).toHaveLength(1);
      fireEvent.click(link);
      expect(window.location.pathname).toBe("/simple/d");
      expect(screen.getByText("exports")).toBeInTheDocument();
      await act(async () => go());
      expect(await screen.findByText("dashboards")).toBeInTheDocument();
      cleanup();
      show(<Dashboards />);
      // There on the first drawing, with no moment of an empty page.
      expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
      expect(calls).toHaveLength(1);
    });

    it("goes on without the data when it takes too long", async () => {
      answered(new Promise(() => {}));
      window.history.replaceState(null, "", "/simple/exports");
      stop = readBefore((url) => readPage(url, "nb"));
      show(<Where />);
      act(() => navigate("/simple/d"));
      expect(screen.getByText("exports")).toBeInTheDocument();
      expect(await screen.findByText("dashboards")).toBeInTheDocument();
    });

    it("waits for a new answer when something was changed since the last", async () => {
      answered();
      await act(async () => void (await readPage("/simple/d", "nb")));
      expect(readPage("/simple/d", "nb")).toBeNull();
      seen.written();
      expect(readPage("/simple/d", "nb")).not.toBeNull();
    });
  });

  describe("before the page's code has loaded", () => {
    const CONFIG = { enabled: true, default_view: "simple", locale: "nb" };
    const answered = () =>
      serve(async (at) => {
        if (at === "GET /simple/config") return { body: CONFIG };
        if (at.startsWith(`GET ${AT}`)) return { body: inPeriod("last12", 1111) };
        return { body: { dashboards: [], front: ID, answers: [], can: { change: false, build: false } } };
      });
    const settled = () => new Promise((done) => setTimeout(done, 200));
    afterEach(() => api.setToken(null));

    it("asks for what the front page shows, and the page takes those answers over", async () => {
      api.setToken("t");
      rememberFront(ID);
      const calls = answered();
      readFirstPage("/simple");
      await settled();
      const asked = calls.map((c) => c.at);
      expect(asked).toEqual(expect.arrayContaining(["GET /simple/home?quick=true&locale=nb", "GET /simple/dashboards?locale=nb"]));
      expect(asked.filter((at) => at.startsWith(`GET ${AT}`))).toHaveLength(1);

      show(<Dashboards />);
      await screen.findByRole("heading", { level: 1 });
      await settled();
      // The list was asked for once: the page did not ask again.
      expect(calls.filter((c) => c.at === "GET /simple/dashboards?locale=nb")).toHaveLength(1);
    });

    it("asks for what the address names, and for nothing where the page reads it itself", async () => {
      api.setToken("t");
      const calls = answered();
      readFirstPage(`/simple/d/${ID}`);
      readFirstPage("/simple/settings");
      readFirstPage("/simple/new/abc");
      await settled();
      expect(calls.map((c) => c.at).filter((at) => at !== "GET /simple/config")).toEqual([`GET ${AT}?locale=nb`, "GET /simple/settings"]);
    });

    it("asks for nothing when nobody is signed in", async () => {
      const calls = answered();
      readFirstPage("/simple");
      await settled();
      expect(calls).toHaveLength(0);
    });
  });
});

