import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, configure, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Handler } from "./helpers";
import { fixtures, payload, serve, show } from "./helpers";
import { Names } from "../parts/Opening";
import MessageStep from "../steps/MessageStep";

const SLUG = "revenue-per-customer-per-month";
const NO_NETWORK = new TypeError("Failed to fetch");

configure({ asyncUtilTimeout: 5000 });
beforeEach(() => {
  window.scrollTo = vi.fn() as any;
  vi.resetModules();
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

async function visit(path: string, handler: Handler, state: unknown = null) {
  window.history.replaceState(state, "", path);
  const calls = serve((at, init) => {
    if (at === "GET /simple/config") return { body: { enabled: true, default_view: "simple", locale: "nb" } };
    if (at === "GET /auth/status") return { body: { auth_enabled: false, needs_setup: false } };
    return handler(at, init);
  });
  const { default: SimpleApp } = await import("../SimpleApp");
  const { AuthProvider: Auth } = await import("../../AuthContext");
  render(
    <Auth>
      <SimpleApp />
    </Auth>,
  );
  return { calls, user: userEvent.setup() };
}
const home = (over = {}) => ({ body: { ...structuredClone(fixtures.home), can_ask: true, ...over } });

describe("a question asked without network", () => {
  const asks = async () => {
    const net = { up: false };
    const { calls, user } = await visit("/simple", (at) => {
      if (at.startsWith("GET /simple/home")) return home();
      if (!net.up) return NO_NETWORK;
      if (at === "POST /wizard/sessions") return { body: payload("goal") };
      if (at.endsWith("/answer")) return { body: payload("result") };
      return { status: 404, body: {} };
    });
    await user.type(await screen.findByRole("textbox"), "hvem skylder oss penger");
    await user.click(screen.getByRole("button", { name: "Spør" }));
    await screen.findByText(/Ingen nett\. Spørsmålet sendes når du er på nett igjen\./);
    return { net, calls, user };
  };

  it("is kept, said without alarm, and sent once when the network is back", async () => {
    const { net, calls } = await asks();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/serveren/i)).toBeNull();
    net.up = true;
    act(() => {
      window.dispatchEvent(new Event("online"));
      window.dispatchEvent(new Event("online"));
    });
    await waitFor(() => expect(window.location.pathname).toMatch(/^\/simple\/new\//));
    const sent = calls.filter((c) => c.at.endsWith("/answer"));
    expect(sent).toHaveLength(1);
    expect(sent[0].body.text).toBe("hvem skylder oss penger");
    expect(localStorage.getItem("havn_question")).toBeNull();
  });

  it("can be taken back", async () => {
    const { net, calls, user } = await asks();
    await user.click(screen.getByRole("button", { name: "Ikke send det" }));
    net.up = true;
    act(() => void window.dispatchEvent(new Event("online")));
    expect(localStorage.getItem("havn_question")).toBeNull();
    expect(calls.some((c) => c.at.endsWith("/answer"))).toBe(false);
  });
});

describe("the first page", () => {
  const late = { day: "2026-12-28", sources: ["shop"], at: null };

  it("says which day is not loaded, with one press that loads it", async () => {
    const { calls, user } = await visit("/simple", (at) => {
      if (at.startsWith("GET /simple/home")) return home({ late, can_load: true });
      return at === "POST /wizard/sessions" ? { body: payload("loading_pending") } : { status: 404, body: {} };
    });
    expect(await screen.findByText(/28\. desember.* er ikke hentet ennå\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hent nå" }));
    await waitFor(() => expect(calls.find((c) => c.at === "POST /wizard/sessions")?.body.kind).toBe("load_source"));
  });

  const id = "ws_000000000001";
  const open = (state: string) => ({ id, kind: "new_question", state, updated_at: new Date().toISOString(), about: "hva taper vi penger på" });

  it("says that an answer is ready until it has been read, and keeps it among what was asked before", async () => {
    const recent = [{ id, text: "hva taper vi penger på", at: new Date().toISOString() }, { slug: SLUG, text: "hvem kjøper mest", at: "2026-12-01T10:00:00+00:00" }];
    const answer = (path: string) => (path.startsWith("GET /simple/home") ? home({ open_sessions: [open("result")], recent }) : { status: 404, body: {} });
    const { user, calls } = await visit("/simple", answer);
    expect(await screen.findByRole("link", { name: "Se svaret" })).toHaveAttribute("href", `/simple/new/${id}`);
    await user.click(screen.getByRole("button", { name: "Dette har du spurt om før" }));
    expect(screen.getByRole("link", { name: "hvem kjøper mest" })).toHaveAttribute("href", `/simple/a/${SLUG}`);
    // The same question again, typed another way, opens the answer it has.
    await user.type(screen.getByRole("textbox"), "Hvem kjøper mest?{Enter}");
    await waitFor(() => expect(window.location.pathname).toBe(`/simple/a/${SLUG}`));
    expect(calls.some((c) => c.at === "POST /wizard/sessions")).toBe(false);
  });

  it("leaves one that has been read in the list alone", async () => {
    localStorage.setItem("havn.simple.read", JSON.stringify([id]));
    await visit("/simple", (path) => (path.startsWith("GET /simple/home") ? home({ open_sessions: [open("result")], recent: [] }) : { status: 404, body: {} }));
    await screen.findByRole("textbox");
    expect(screen.queryByText(/hva taper vi penger på/)).toBeNull();
  });

  it("says that a question is being worked out, and when it is ready", async () => {
    let state = "building";
    await visit("/simple", (path) => {
      if (path.startsWith("GET /simple/home")) return home({ open_sessions: [open(state)] });
      if (path.startsWith("GET /wizard/sessions/")) return { body: payload((state = "result")) };
      return { status: 404, body: {} };
    });
    expect(await screen.findByText(/Jobber med svaret/)).toBeInTheDocument();
    expect(await screen.findByText("Svaret er klart", undefined, { timeout: 8000 })).toBeInTheDocument();
  }, 12_000);

  it("gives a deleted answer back", async () => {
    const { calls, user } = await visit("/simple", (path) => {
      if (path.startsWith("GET /simple/home")) return home();
      return path.endsWith("/put-back") ? { body: { slug: SLUG } } : { status: 404, body: {} };
    }, { deleted: SLUG, title: "Kunder", whole: false });
    expect(await screen.findByText(/«Kunder» er slettet\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Angre" }));
    await waitFor(() => expect(calls.some((c) => c.at === `POST /simple/answers/${SLUG}/put-back`)).toBe(true));
  });
});

describe("an objection", () => {
  const said = { asked: "det kan ikke stemme", first: null, lines: ["Drill 18 V: 549 solgt."] };
  const at = async (told: unknown) => {
    const step = (pending: boolean) => ({ ...payload("goal"), step: { ...payload("goal").step, id: "st_told", pending, props: pending ? {} : { reply: told, change: !told } } });
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (path) => {
      if (path.startsWith("POST /wizard/sessions/")) return { body: step(true) };
      if (path.startsWith("GET /wizard/sessions/")) return { body: step(false) };
      if (path.startsWith("GET /simple/answers/")) return { body: { ...structuredClone(fixtures.answer), can: { ...fixtures.answer.can, ask: true } } };
      return path === "POST /wizard/sessions" ? { body: payload("goal") } : { status: 404, body: {} };
    });
    await user.click(await screen.findByRole("button", { name: "Spør om svaret" }));
    await user.type(screen.getByRole("textbox"), "det kan ikke stemme{Enter}");
    return { calls, user };
  };

  it("is answered on the page it is about, and can still become another calculation", async () => {
    const { calls } = await at(said);
    expect(await screen.findByText(/Tallene under står som de er/)).toBeInTheDocument();
    expect(await screen.findByText("Drill 18 V: 549 solgt.", undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(window.location.pathname).toBe(`/simple/a/${SLUG}`);
    expect(calls.filter((c) => c.at === "POST /wizard/sessions").map((c) => c.body.kind)).toEqual(["ask_about"]);
    expect(screen.getByRole("button", { name: "Endre tallene etter det jeg skrev" })).toBeInTheDocument();
  });

  it("changes the answer only when the server says that is what was asked for", async () => {
    const { calls } = await at(null);
    await waitFor(() => expect(calls.filter((c) => c.at === "POST /wizard/sessions").map((c) => c.body.kind)).toEqual(["ask_about", "new_question"]), { timeout: 4000 });
  });

  it("can be asked as a question of its own where the answer does not hold it", async () => {
    await at({ asked: "det kan ikke stemme", first: null, lines: ["Det er regnet uten mva."], not_here: true });
    expect(await screen.findByText("Det er regnet uten mva.", undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(window.location.pathname).toBe(`/simple/a/${SLUG}`);
    expect(screen.getByRole("button", { name: "Still det som et nytt spørsmål" })).toBeInTheDocument();
  });
});

it("keeps a size and a short ending to the name, and lets a company name break between its words", () => {
  const of = (label: string) => ({ label, value: 1, text: "1 kr" });
  show(<Names of={{ rows: ["Drill 18 V", "Aasen Landskap AS", "Batteri 5 Ah stor"].map(of), about: null } as any} label="x" />);
  const tied = (name: string) => name.replace(/_/g, "\u00a0");
  expect(screen.getAllByRole("rowheader").map((x) => x.textContent)).toEqual([tied("Drill_18_V"), tied("Aasen Landskap_AS"), tied("Batteri_5_Ah stor")]);
});

it("tells how a server is made to start things only to who may do it, and folded away", async () => {
  const at = async (role: string, engineer: boolean) => {
    vi.doMock("../../AuthContext", async (real) => ({ ...(await real<object>()), useMe: () => ({ username: "a", role }) }));
    const { default: Asleep } = await import("../parts/Asleep");
    const { EngineerContext } = await import("../context");
    const { render: draw } = await import("@testing-library/react");
    return draw(<EngineerContext.Provider value={engineer}><Asleep /></EngineerContext.Provider>);
  };
  for (const [role, engineer] of [["editor", true], ["admin", false]] as const) {
    const { container, unmount } = await at(role, engineer);
    expect(container).toHaveTextContent(/^Tallene hentes ikke av seg selv ennå\. Be den som drifter havn slå det på\.$/);
    unmount();
    vi.resetModules();
  }
  const { container } = await at("admin", true);
  expect(container).not.toHaveTextContent("--schedule");
  await userEvent.click(screen.getByRole("button", { name: "For den som drifter havn" }));
  expect(container).toHaveTextContent("havn serve --schedule");
  vi.doUnmock("../../AuthContext");
});

describe("the saved page", () => {
  const step = (over = {}) => ({ ...fixtures.question_done.step, props: { ...fixtures.question_done.step.props, ...over } });
  const page = (over = {}) => show(<MessageStep step={step(over)} session={fixtures.question_done.session} sending={false} send={vi.fn()} {...({} as any)} />);

  it("lets him show it to somebody at once, where links are on", () => {
    page({ show: { about: SLUG, title: "Omsetning" } });
    expect(screen.getByRole("button", { name: "Vis til noen" })).toBeInTheDocument();
  });

  it("says when nothing will load by itself", () => {
    page({ show: false, asleep: true });
    expect(screen.queryByRole("button", { name: "Vis til noen" })).toBeNull();
    expect(screen.getByText(/Tallene hentes ikke av seg selv ennå\./)).toBeInTheDocument();
  });
});
