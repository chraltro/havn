import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, configure, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Handler } from "./helpers";
import { fixtures, payload, serve } from "./helpers";

const CONFIG = { enabled: true, default_view: "engineer", locale: "nb" };
const SLUG = "revenue-per-customer-per-month";

// Each test loads the view afresh, which can take more than the default second on a busy machine.
configure({ asyncUtilTimeout: 5000 });

beforeEach(() => {
  window.scrollTo = vi.fn() as any;
  vi.resetModules();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});

/** The whole view at `path`, against a server that answers with the recorded payloads. */
async function visit(path: string, handler: Handler = () => ({ status: 404, body: {} }), config = CONFIG, auth = false, state: unknown = null) {
  window.history.replaceState(state, "", path);
  const calls = serve((at, init) => {
    if (at === "GET /simple/config") return { body: config };
    if (at === "GET /auth/status") return { body: { auth_enabled: auth, needs_setup: false } };
    return handler(at, init);
  });
  // A fresh copy per test: the config is read once per page load.
  const { default: SimpleApp } = await import("../SimpleApp");
  const { AuthProvider: Auth } = await import("../../AuthContext");
  render(
    <Auth>
      <SimpleApp />
    </Auth>,
  );
  return { calls, user: userEvent.setup() };
}
const home = (over = {}): Handler => (at) =>
  at.startsWith("GET /simple/home") ? { body: { ...structuredClone(fixtures.home), ...over } } : { status: 404, body: {} };

/** What is seldom done with an answer is behind one word. */
const fromMenu = async (user: ReturnType<typeof userEvent.setup>, name: string) => {
  await user.click(await screen.findByRole("button", { name: "Mer" }));
  await user.click(screen.getByRole("menuitem", { name }));
};

// Somebody has put them on the front page.
for (const a of fixtures.home.answers as { front?: string }[]) a.front = "2026-12-01T10:00:00+00:00";

describe("the first page", () => {
  it("has one sentence and one action before any data is connected", async () => {
    const { calls, user } = await visit("/simple", (at) => {
      if (at.startsWith("GET /simple/home")) return { body: fixtures.home_empty };
      if (at === "POST /wizard/sessions") return { body: payload("choose_source") };
      return { status: 404, body: {} };
    });
    expect(await screen.findByRole("heading", { name: "Få svar fra egne tall" })).toHaveFocus();
    expect(screen.getAllByRole("button", { name: "Koble til en datakilde" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Still et nytt spørsmål" })).toBeNull();
    // Words that go nowhere are not a press of the button.
    await user.keyboard("Hva solgte vi for?{Enter}");
    expect(calls.some((c) => c.at.startsWith("POST"))).toBe(false);
    document.querySelector("h1")!.blur();
    document.querySelector("h1")!.focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { name: "Hvor ligger dataene?" })).toBeInTheDocument();
    expect(window.location.pathname).toBe(`/simple/new/${fixtures.choose_source.session.id}`);
    expect(calls.find((c) => c.at.startsWith("POST"))?.body).toEqual({ kind: "new_source", locale: "nb" });
    // The page opened on the step it was handed.
    expect(calls.some((c) => c.at.startsWith("GET /wizard"))).toBe(false);
  });

  it("shows no answer that nobody has put there, and says how it is done", async () => {
    const answers = (fixtures.home.answers as object[]).map((a) => ({ ...a, front: undefined }));
    await visit("/simple", home({ answers }));
    expect(await screen.findByText(/^Forsiden din er tom\./)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Omsetning per kunde per måned" })).toBeNull();
    expect(screen.queryByText("Lagrede svar")).toBeNull();
  });

  it("is there before the answers' numbers are", async () => {
    const bare = structuredClone(fixtures.home.answers as object[]).map((a) => ({ ...a, preview: null, headline: null, checks: [] }));
    const { calls } = await visit("/simple", (at, init) =>
      at.startsWith("GET /simple/home?quick=true") ? home({ answers: bare, pending: true })(at, init) : home()(at, init),
    );
    const link = await screen.findByRole("link", { name: "Omsetning per kunde per måned" });
    await waitFor(() => expect(link.closest("article")).toHaveTextContent(/1.230.112/));
    expect(calls.filter((c) => c.at.startsWith("GET /simple/home")).map((c) => c.at)).toEqual([
      "GET /simple/home?quick=true&locale=nb",
      "GET /simple/home?locale=nb",
    ]);
    expect(screen.queryByText(/kunne ikke/i)).toBeNull();
  });

  it("shows each answer as one figure with its check, linked to its page", async () => {
    const { user } = await visit("/simple", home());
    const link = await screen.findByRole("link", { name: "Omsetning per kunde per måned" });
    expect(link).toHaveAttribute("href", `/simple/a/${SLUG}`);
    const plate = link.closest("article")!;
    expect(plate).toHaveTextContent(/1.230.112 i november 2026/);
    expect(plate).toHaveTextContent(/Kontrollert, oppdatert/);
    expect(within(plate).getByRole("img", { name: /^omsetning/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Meny" }));
    expect(screen.getByRole("menuitem", { name: "Ingeniørvisning for den som bygger" })).toHaveAttribute("href", "/");
    expect(document.documentElement.lang).toBe("nb");
  });

  it("sends a typed question at once, and puts the cursor in the field when there is none", async () => {
    const { calls, user } = await visit("/simple", (at, init) =>
      at.startsWith("POST /wizard/sessions") ? { body: payload(at.endsWith("/answer") ? "plan_review" : "goal") } : home()(at, init),
    );
    await user.click(await screen.findByRole("button", { name: "Spør" }));
    const field = screen.getByRole("textbox", { name: "Hva vil du vite?" });
    expect(field).toHaveFocus();
    expect(field).toHaveAccessibleDescription("Skriv et spørsmål først.");
    expect(calls.some((c) => c.at.startsWith("POST"))).toBe(false);
    await user.keyboard("Hvem betaler sent?{Enter}");
    await waitFor(() => expect(window.location.pathname).toMatch(/^\/simple\/new\//));
    expect(calls.filter((c) => c.at.startsWith("POST")).map((c) => c.body)).toMatchObject([
      { kind: "new_question" },
      { action: "continue", values: { selected: [] }, text: "Hvem betaler sent?" },
    ]);
  });

  it("has the cursor in the field for somebody sent here to ask, and says when the password is somebody else's", async () => {
    await visit("/simple?ask", home({ given_password: true }));
    expect(await screen.findByRole("textbox", { name: "Hva vil du vite?" })).toHaveFocus();
    expect(screen.getByRole("link", { name: "Velg ditt eget" })).toHaveAttribute("href", "/simple/settings");
  });

  it("starts a ready question by its id", async () => {
    const { calls, user } = await visit("/simple", (at, init) =>
      at.startsWith("POST /wizard/sessions")
        ? { body: payload(at.endsWith("/answer") ? "plan_review" : "goal") }
        : home({ ready: [{ id: "overdue", text: "Hvem skylder oss penger?" }] })(at, init),
    );
    await user.click(await screen.findByRole("button", { name: "Hvem skylder oss penger?" }));
    await waitFor(() => expect(calls.find((c) => c.at.endsWith("/answer"))?.body).toMatchObject({ action: "continue", values: { selected: ["overdue"] }, text: null }));
  });

  it("connects a data source from the page that lists them, for those who may", async () => {
    const { calls, user } = await visit("/simple/sources", (at, init) =>
      at === "POST /wizard/sessions" ? { body: payload("choose_source") } : home({ can_connect: true })(at, init));
    await user.click(await screen.findByRole("button", { name: "Koble til en datakilde" }));
    await waitFor(() => expect(calls.find((c) => c.at.startsWith("POST"))?.body).toMatchObject({ kind: "new_source" }));
    cleanup();
    await visit("/simple/sources", home({ can_connect: false }));
    await screen.findByRole("heading", { name: "Datakilder" });
    // What the page showed last time stands until the server has answered again.
    await waitFor(() => expect(screen.queryByRole("button", { name: "Koble til en datakilde" })).toBeNull());
  });

  it("names a source that did not load or is not the real system", async () => {
    const [source] = fixtures.home.sources;
    await visit("/simple", home({ sources: [
      { ...source, name: "a", label: "Tripletex", status: "failed" },
      { ...source, name: "b", label: "Fiken", test_server: true },
    ] }));
    expect(await screen.findByText(/^Tripletex ble ikke hentet sist/), "never folded away").toBeInTheDocument();
    expect(screen.queryByText(/^2 kilder/)).toBeNull();
    expect(screen.getByText("Dataene kommer fra en testserver, ikke fra Fiken.")).toBeInTheDocument();
  });

  it("switches to dark and back, and remembers it for the simple view alone", async () => {
    const { user } = await visit("/simple", home());
    await user.click(await screen.findByRole("button", { name: "Meny" }));
    await user.click(screen.getByRole("menuitem", { name: "Bytt til mørk" }));
    expect(localStorage.getItem("havn_simple_theme")).toBe("dark");
    expect(localStorage.getItem("havn_color_theme")).toBeNull();
    expect(screen.queryByRole("menu"), "the menu does not stay open over the page").toBeNull();
    await user.click(screen.getByRole("button", { name: "Meny" }));
    await user.click(screen.getByRole("menuitem", { name: "Bytt til lys" }));
    expect(localStorage.getItem("havn_simple_theme")).toBe("light");
  });

  it("puts a drafted report in front of the answers", async () => {
    const period = { id: "month:2026-11", kind: "month", start: "2026-11-01", end: "2026-12-01" };
    await visit("/simple", home({ review: [{ id: "m1", title: "Møterapport", period, state: "draft", review: true, refresh_failed: true }] }));
    expect(await screen.findByText("Klar til gjennomgang. Nye data ble ikke hentet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Åpne" })).toHaveAttribute("href", "/simple/reports/m1");
    expect(screen.getByRole("link", { name: "Rapporter" })).toHaveAttribute("href", "/simple/reports");
  });

  it("leads to each kind of page from the top once there is one, and from the foot until then", async () => {
    const with_ = (made: object) => (at: string, init: RequestInit) => (at === "GET /simple/menu" ? { body: made } : home({ made } as object)(at, init));
    const { user } = await visit("/simple", with_({ answers: true, dashboards: true, reports: false }));
    const top = await screen.findByRole("navigation", { name: "Meny" });
    expect(within(top).getAllByRole("link").map((x) => [x.textContent, x.getAttribute("href")])).toEqual([["Svar", "/simple/answers"], ["Dashbord", "/simple/d"]]);
    await user.click(await screen.findByRole("button", { name: "Mer i havn" }));
    const foot = screen.getByRole("navigation", { name: "Mer i havn" });
    expect(within(foot).getByRole("link", { name: "Rapporter" })).toHaveAttribute("href", "/simple/reports");
    expect(within(foot).queryByRole("link", { name: "Dashbord" })).toBeNull();
  });

  it("lists every answer by its name", async () => {
    await visit("/simple/answers", home());
    expect(await screen.findByRole("link", { name: "Omsetning per kunde per måned" })).toHaveAttribute("href", `/simple/a/${SLUG}`);
  });

  it("makes a dashboard at once from the foot", async () => {
    const { calls, user } = await visit("/simple", (at, init) =>
      at === "POST /wizard/sessions" ? { body: payload("goal") } : at.startsWith("GET /simple/dashboards") ? { body: { dashboards: [], answers: [], front: null, bin: [], can: { change: true, build: true } } } : home()(at, init));
    await user.click(await screen.findByRole("button", { name: "Mer i havn" }));
    await user.click(screen.getByRole("button", { name: "Lag dashbord for meg" }));
    await waitFor(() => expect(calls.find((c) => c.at === "POST /wizard/sessions")?.body).toMatchObject({ kind: "new_dashboard", at_once: true }));
  });

  it("groups the links at the foot under what they are for", async () => {
    const { user } = await visit("/simple", home());
    const line = await screen.findByRole("button", { name: "Mer i havn" });
    expect(screen.queryByRole("navigation", { name: "Mer i havn" }), "one closed line until it is asked for").toBeNull();
    await user.click(line);
    const more = screen.getByRole("navigation", { name: "Mer i havn" });
    expect(screen.getByRole("link", { name: "Se kildene" })).toBeInTheDocument();
    const names = (group: string) =>
      within(within(more).getByRole("list", { name: group }))
        .getAllByRole("listitem")
        .map((item) => item.textContent);
    expect(names("Del og eksporter")).toEqual(["Eksporter", "Tallene i Excel"]);
    // Without an account of its own nobody is kept out of the engineer view, and its link is in sight here, not only in the menu.
    expect(names("Oppsett")).toEqual(["Innstillinger", "Ingeniørvisning for den som bygger"]);
    expect(within(more).getAllByRole("list")).toHaveLength(3);
  });

  it("lets an editor add a file, and shows an administrator what others have asked for", async () => {
    await visit("/simple", home({ can_connect: false, can_upload: true, sources: [], answers: [], has_data: false }));
    expect(await screen.findByRole("button", { name: "Koble til en datakilde" })).toBeInTheDocument();
    expect(screen.getByText(/Last opp et regneark/)).toBeInTheDocument();
    cleanup();
    const asked = [{ id: "a1", at: "2026-12-10T06:00:00+00:00", name: "Samira", what: "Tripletex" }];
    const { calls, user } = await visit("/simple", (at, init) => (at.startsWith("DELETE") ? { body: {} } : home({ asked })(at, init)));
    expect(await screen.findByText(/Samira ber om at du kobler til Tripletex/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Fjern forespørselen om Tripletex" }));
    expect(calls.map((c) => c.at)).toContain("DELETE /simple/asked/a1");
  });

  it("keeps what was asked before in a closed line under the figures", async () => {
    const { user } = await visit("/simple", home({ recent: [{ id: "ws_1", text: "hva taper vi penger på", at: "2026-12-28T10:00:00", slug: null }] }));
    const line = await screen.findByRole("button", { name: "Dette har du spurt om før" });
    const figure = screen.getByRole("link", { name: "Omsetning per kunde per måned" });
    expect(figure.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText("hva taper vi penger på")).toBeNull();
    await user.click(line);
    expect(screen.getByText("hva taper vi penger på")).toBeInTheDocument();
  });

  it("has the links open while there is nothing else to look at", async () => {
    await visit("/simple", home({ answers: [], has_data: true }));
    expect(await screen.findByRole("navigation", { name: "Mer i havn" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mer i havn" })).toBeNull();
  });

  it("leaves out a group that has nothing in it", async () => {
    const { user } = await visit("/simple", home({ can_connect: false, can_ask: false }));
    await user.click(await screen.findByRole("button", { name: "Mer i havn" }));
    const more = screen.getByRole("navigation", { name: "Mer i havn" });
    expect(within(more).queryByRole("list", { name: "Lag nytt" })).toBeNull();
    expect(within(more).getByRole("list", { name: "Del og eksporter" })).toBeInTheDocument();
  });

  it("says on the card how the number differs from the question", async () => {
    const answers = structuredClone(fixtures.home.answers);
    answers[0].caveat = "Dette er driftsmarginen.";
    await visit("/simple", home({ answers }));
    const plate = (await screen.findByRole("link", { name: "Omsetning per kunde per måned" })).closest("article")!;
    expect(plate).toHaveTextContent("Dette er driftsmarginen.");
    expect(within(plate).getAllByRole("link")[0]).toHaveAttribute("href", `/simple/a/${SLUG}`);
  });

  it("does not show a number that cannot be", async () => {
    const answers = structuredClone(fixtures.home.answers);
    Object.assign(answers[0], { status: "failed", headline: { ...answers[0].headline, value: null, periods: [], impossible: true } });
    await visit("/simple", home({ answers }));
    expect((await screen.findByRole("link", { name: "Omsetning per kunde per måned" })).closest("article")).toHaveTextContent(/fordi det ble umulig/);
  });

  it("checks an answer again when it was built after its last check", async () => {
    const answers = structuredClone(fixtures.home.answers);
    answers[0].status = "stale";
    const failed = [{ id: "control_x", label: "Totalen", status: "fail", detail: "Avviker med 10,00" }];
    const { calls } = await visit("/simple", (at) =>
      at.startsWith("GET /simple/home")
        ? { body: { ...fixtures.home, answers } }
        : { body: { checked_at: "2026-12-21T10:00:00+00:00", checks: failed } },
    );
    expect(await screen.findByText(/^Totalen: Avviker med 10,00\./)).toBeInTheDocument();
    expect(calls.filter((c) => c.at.startsWith("POST")).map((c) => c.at)).toEqual([
      `POST /simple/answers/${SLUG}/check?locale=nb`,
    ]);
  });

  it("offers work left half done, and hides sessions still on their first question", async () => {
    const open = (id: string, state: string) => ({ id, kind: "new_question", state, updated_at: "2026-12-21T10:00:00+00:00" });
    await visit("/simple", home({ open_sessions: [open("ws_a", "goal"), open("ws_b", "plan_review"),
      { ...open("ws_c", "upload"), kind: "new_source" }] }));
    expect(await screen.findAllByRole("button", { name: "Fortsett" })).toHaveLength(1);
  });

  it("shows the newest piece of open work and folds the rest", async () => {
    const open = (id: string, day: number) => ({ id, kind: "new_question", state: "plan_review", updated_at: `2026-12-${day}T10:00:00+00:00` });
    const { user } = await visit("/simple", home({ open_sessions: [open("ws_a", 19), open("ws_new", 21), open("ws_c", 20)] }));
    expect(await screen.findAllByRole("button", { name: "Fortsett" })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Vis 2 til" }));
    const all = screen.getAllByRole("button", { name: "Fortsett" });
    expect(all).toHaveLength(3);
    await user.click(all[0]);
    expect(window.location.pathname).toBe("/simple/new/ws_new");
  });

  it("offers nothing a reader may not do", async () => {
    await visit("/simple", home({ can_ask: false, can_connect: false }));
    await screen.findByRole("link", { name: /Omsetning/ });
    expect(screen.queryAllByRole("button").map((b) => b.textContent)).toEqual(["Meny", "Mer i havn"]);
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("says when the server cannot be reached, and loads on retry", async () => {
    let down = true;
    const { user } = await visit("/simple", (at, init) => (down ? { status: 400, body: { detail: "x" } } : home()(at, init)));
    const retry = await screen.findByRole("button", { name: "Prøv igjen" });
    down = false;
    await user.click(retry);
    expect(await screen.findByRole("link", { name: /Omsetning/ })).toBeInTheDocument();
  });
});

describe("a wizard session", () => {
  const at = (name: string) => `/simple/new/${fixtures[name].session.id}`;

  it("never flashes the progress screen for work that is done within 300 ms", async () => {
    let step = "goal";
    const { user } = await visit(at("goal"), (path) => {
      if (path.startsWith("POST")) step = "planning_pending";
      else if (step === "planning_pending") step = "plan_review";
      return { body: payload(step) };
    });
    const seen: string[] = [];
    new MutationObserver(() => {
      const h = document.querySelector("h1")?.textContent;
      if (h && h !== seen[seen.length - 1]) seen.push(h);
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
    await user.click(await screen.findByRole("button", { name: "Omsetning per måned" }));
    expect(await screen.findByRole("heading", { name: "Omsetning per kunde per måned" })).toBeInTheDocument();
    expect(seen).not.toContain("Regner ut svaret");
  });

  it("shows the progress screen when the work takes longer", async () => {
    let step = "goal";
    const { user } = await visit(at("goal"), (path) => {
      if (path.startsWith("POST")) step = "planning_pending";
      return { body: payload(step) };
    });
    await user.click(await screen.findByRole("button", { name: "Omsetning per måned" }));
    expect(await screen.findByRole("heading", { name: "Regner ut svaret" })).toBeInTheDocument();
  });

  it("follows an answer that starts another session, in the address too", async () => {
    const { user } = await visit(at("source_done"), (path) => ({ body: payload(path.startsWith("POST") ? "goal" : "source_done") }));
    await user.click(await screen.findByRole("button", { name: "Still det første spørsmålet" }));
    expect(await screen.findByRole("heading", { name: "Hva vil du vite?" })).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe(at("goal")));
  });

  it("names a component it does not know instead of guessing", async () => {
    const odd = payload("goal");
    odd.step.component = "hologram";
    await visit(at("goal"), () => ({ body: odd }));
    expect(await screen.findByText(/hologram/)).toBeInTheDocument();
  });

  it("says the settings are wrong when the server says so, in both languages until one is chosen", async () => {
    window.history.replaceState(null, "", "/simple");
    serve((at) =>
      at === "GET /simple/config"
        ? { status: 500, body: { detail: "project.yml: 'database' must be a mapping, not int 3" } }
        : { body: { auth_enabled: false, needs_setup: false } },
    );
    const { default: SimpleApp } = await import("../SimpleApp");
    const { AuthProvider: Auth } = await import("../../AuthContext");
    render(
      <Auth>
        <SimpleApp />
      </Auth>,
    );
    expect(await screen.findByText(/Innstillingene for havn har en feil.*The settings of havn have an error/)).toBeInTheDocument();
  });

  it("keeps the screen and what was typed when the connection drops", async () => {
    let down = false;
    const { user } = await visit(at("goal"), () => (down ? new TypeError("Failed to fetch") : { body: payload("goal") }));
    const field = await screen.findByLabelText("Med egne ord");
    down = true;
    await user.type(field, "snittbeløp{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Ingen nett. Det sendes når du er på nett igjen");
    expect(field).toHaveValue("snittbeløp");
  });
});

describe("an answer", () => {
  const answer = (over = {}) => ({ body: { ...structuredClone(fixtures.answer), ...over } });

  it("deletes only after a second press, and goes to the first page", async () => {
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at, init) =>
      at.includes("/uses") ? { body: { dashboards: ["God jul"], reports: [], links: 0, tables: [], jobs: 0 } } : at.startsWith("GET /simple/answers") ? answer() : at.startsWith("DELETE") ? { body: {} } : home()(at, init),
    );
    await user.click(await screen.findByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Slett svaret" }));
    expect(await screen.findByText(/God jul/)).toBeInTheDocument();
    expect(calls.some((c) => c.at.startsWith("DELETE"))).toBe(false);
    expect(screen.getByRole("button", { name: "Behold som det er" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "Mer" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Slett svaret" }));
    await user.click(screen.getByRole("button", { name: "Slett svaret" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple"));
    expect(calls.map((c) => c.at)).toContain(`DELETE /simple/answers/${SLUG}`);
  });

  it("says that everything is hidden, and by whom, with nothing else on the page", async () => {
    await visit(`/simple/a/${SLUG}`, (path, init) =>
      path.startsWith("GET /simple/answers") ? answer({ hidden: ["Sykedager"], shut: { by: "Geir" }, headline: null }) : home()(path, init));
    expect(await screen.findByText("Geir har skjult disse tallene.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/kontroller stemmer|Last ned|linjer har andre tall/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Vis til noen" })).toBeNull();
  });

  it("shows hidden values to an administrator who asks, on this page only and never in the file", async () => {
    const stars = structuredClone(fixtures.answer.table);
    const at = stars.columns.findIndex((c: any) => c.name === "customer_name");
    const named = structuredClone(stars);
    stars.columns[at].hidden = true;
    for (const r of stars.rows) r[at] = "*** 3f9a1c2e";
    const can = { ...fixtures.answer.can, reveal: true };
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (path, init) => {
      if (!path.startsWith("GET /simple/answers")) return home()(path, init);
      return answer({ hidden: ["Kunde"], can, table: path.includes("reveal=1") ? named : stars });
    });
    expect(await screen.findByText(/^Skjult: Kunde\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Vis tallene" }));
    expect(screen.queryByText(named.rows[0][at])).toBeNull();
    await user.click(screen.getByRole("button", { name: "Vis skjulte verdier" }));
    expect((await screen.findAllByText(named.rows[0][at])).length).toBeGreaterThan(0);
    expect(calls.filter((c) => c.at.includes("reveal=1"))).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Skjul igjen" }));
    expect(screen.queryByText(named.rows[0][at])).toBeNull();
  });

  it("follows an update to its end, then checks the new numbers", async () => {
    const fresh = { last_built_at: "2026-12-22T06:00:00+01:00", last_sync_at: "2026-12-22T06:00:00+01:00" };
    let polls = 0;
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) => {
      if (at.startsWith("GET") && at.endsWith("/refresh")) return { body: { running: ++polls < 2, failed: false } };
      if (at.endsWith("/refresh")) return { body: { status: "started" } };
      if (at.includes("/check")) return { body: { checked_at: "2026-12-22T05:01:00+00:00", checks: fixtures.answer.checks } };
      if (!calls.some((c) => c.at.endsWith("/refresh"))) return answer();
      return answer({ freshness: fresh });
    });
    await fromMenu(user, "Oppdater tallene");
    expect(await screen.findByText(/^Oppdaterer/)).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.at.includes("/check"))).toBe(true), { timeout: 6000 });
    expect(screen.queryByText(/ble ikke fullført/)).toBeNull();
    // The numbers themselves are read once before and once after: only the progress is asked for on the way.
    expect(polls).toBe(2);
    expect(calls.filter((c) => c.at.startsWith(`GET /simple/answers/${SLUG}?`))).toHaveLength(2);
  }, 10_000);

  const TEXT = { text: "Ole Berg skylder mest.", written_at: "2026-12-22T05:00:00+00:00", by: "Claude" };
  const writing = (pending: boolean, tone = "success") => ({
    body: {
      session: { id: "ws_x", kind: "explain_answer", state: "writing", locale: "nb" },
      step: { id: "s", state: pending ? "writing" : "written", component: pending ? "progress" : "message", title: "", pending, props: { tone }, actions: [] },
    },
  });

  it("shows the language model's text with who wrote it, in place of its own sentence", async () => {
    await visit(`/simple/a/${SLUG}`, () => answer({ explanation: TEXT }));
    expect(await screen.findByText(TEXT.text)).toHaveClass("sv-cap");
    expect(screen.getByText(/^Skrevet av kunstig intelligens \(Claude\)/)).toBeInTheDocument();
    expect(document.querySelectorAll(".sv-cap")).toHaveLength(1);
  });

  it("has the text written on request, and shows it when it is there", async () => {
    const can = { refresh: true, delete: true, explain: true };
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) => {
      if (at.endsWith("/wizard/sessions")) return writing(true);
      if (at.includes("/wizard/sessions/")) return writing(false);
      return calls.some((c) => c.at.includes("/wizard/sessions/")) ? answer({ explanation: TEXT }) : answer({ can });
    });
    await user.click(await screen.findByRole("button", { name: /^La språkmodellen skrive/ }));
    expect(await screen.findByText(/skriver om tallene/)).toBeInTheDocument();
    expect(await screen.findByText(TEXT.text, {}, { timeout: 5000 })).toBeInTheDocument();
  }, 10_000);

  it("lets the text be written where it stands, and leaves it alone after an update", async () => {
    const mine = { text: "Ole Berg skylder mest, og har fått purring.", written_at: "2026-12-22T05:00:00+00:00", by: "Ingrid", own: true };
    const can = { refresh: true, delete: true, rename: true };
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.startsWith("PATCH") ? { body: {} } : answer({ can, explanation: calls.some((c) => c.at.startsWith("PATCH")) ? mine : TEXT }),
    );
    await user.click(await screen.findByRole("button", { name: "Rediger teksten" }));
    const field = screen.getByRole("textbox", { name: "Rediger teksten" });
    expect(field).toHaveValue(TEXT.text);
    await user.type(field, "{End} Han er purret.");
    await user.click(screen.getByRole("button", { name: "Lagre teksten" }));
    expect(await screen.findByText(mine.text)).toHaveClass("sv-cap");
    expect(calls.find((c) => c.at.startsWith("PATCH"))!.body).toEqual({ text: `${TEXT.text} Han er purret.` });
    expect(screen.getByText(/^Skrevet av Ingrid/)).toBeInTheDocument();
    // The page's own sentence can be written over too.
    cleanup();
    await visit(`/simple/a/${SLUG}`, () => answer({ can }));
    await user.click(await screen.findByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Rediger teksten" }));
    expect((screen.getByRole("textbox", { name: "Rediger teksten" }) as HTMLTextAreaElement).value).not.toBe("");
  }, 15_000);

  it("says when no text came of it, and keeps its own sentence", async () => {
    const can = { refresh: true, delete: true, explain: true };
    const { user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.endsWith("/wizard/sessions") ? writing(true) : at.includes("/wizard/sessions/") ? writing(false, "info") : answer({ can }),
    );
    await user.click(await screen.findByRole("button", { name: /^La språkmodellen skrive/ }));
    expect(await screen.findByText(/^Det ble ingen tekst/, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(document.querySelector(".sv-cap")?.textContent).toBeTruthy();
  }, 10_000);

  it("writes the text again after an update that changed the numbers", async () => {
    let polls = 0;
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) => {
      if (at.endsWith("/refresh")) return { body: { status: "started" } };
      if (at.includes("/check")) return { body: { checked_at: "2026-12-22T05:01:00+00:00", checks: fixtures.answer.checks } };
      if (at.includes("/wizard/")) return writing(true);
      if (!calls.some((c) => c.at.endsWith("/refresh"))) return answer({ explanation: TEXT });
      polls += 1;
      return polls < 2 ? answer({ refresh: { running: true, failed: false } }) : answer({ can: { refresh: true, delete: true, explain: true } });
    });
    await fromMenu(user, "Oppdater tallene");
    await waitFor(() => expect(calls.some((c) => c.at.endsWith("/wizard/sessions"))).toBe(true), { timeout: 6000 });
  }, 10_000);

  it("says when an update did not go through", async () => {
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.endsWith("/refresh") ? { body: {} } : answer({ refresh: { running: false, failed: true } }),
    );
    await fromMenu(user, "Oppdater tallene");
    expect(await screen.findByText(/ble ikke fullført/, {}, { timeout: 4000 })).toBeInTheDocument();
    expect(calls.some((c) => c.at.includes("/check"))).toBe(false);
  });

  const CAN = { can: { refresh: true, delete: true, rename: true, ask: true } };

  it("goes on from what is typed under it, with the answer in hand", async () => {
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at === "POST /wizard/sessions" ? { body: payload("goal") } : at.startsWith("POST /wizard") ? { body: { ...payload("plan_review"), step: { ...payload("plan_review").step, props: { ...payload("plan_review").step.props, change: true } } } } : at.includes("/reply?") ? { body: { reply: null, time: null } } : answer(CAN),
    );
    await user.type(await screen.findByLabelText("Spør videre eller endre"), "per år i stedet{Enter}");
    await waitFor(() => expect(window.location.pathname).toMatch(/^\/simple\/new\//));
    const sent = calls.filter((c) => c.at.startsWith("POST /wizard"));
    // It is read first, and is a change because the server says so.
    expect(sent[0].body).toMatchObject({ kind: "ask_about" });
    expect(sent[2].body).toEqual({ kind: "new_question", locale: "nb", answer: SLUG });
    expect(sent[3].body).toMatchObject({ action: "continue", text: "per år i stedet", values: { selected: [] } });
  });

  it("is renamed where the name stands, and keeps the old one on Escape or an error", async () => {
    let ok = true;
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.startsWith("PATCH") ? (ok ? { body: { title: "Salg" } } : { status: 403, body: { detail: "Ikke lov" } }) : answer(CAN),
    );
    const old = (await screen.findByRole("heading", { level: 1 })).textContent!;
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Gi nytt navn" }));
    await user.keyboard("Feil{Escape}");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(old);
    expect(calls.some((c) => c.at.startsWith("PATCH"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Gi nytt navn" }));
    // The old name is marked, so a new one is written over it, and "Avbryt" takes it back.
    await user.keyboard("Feil igjen");
    expect(screen.getByLabelText("Navn på svaret")).toHaveValue("Feil igjen");
    await user.click(screen.getByRole("button", { name: "Avbryt" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(old);
    expect(calls.some((c) => c.at.startsWith("PATCH"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Gi nytt navn" }));
    await user.keyboard("Salg");
    await user.click(screen.getByRole("button", { name: "Lagre" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Salg");
    expect(calls.filter((c) => c.at.startsWith("PATCH")).map((c) => c.body)).toEqual([{ title: "Salg" }]);
    ok = false;
    await user.click(screen.getByRole("button", { name: "Mer" }));
    await user.click(screen.getByRole("menuitem", { name: "Gi nytt navn" }));
    await user.clear(screen.getByLabelText("Navn på svaret"));
    await user.keyboard("Annet{Enter}");
    expect(await screen.findByText("Navnet ble ikke lagret. Prøv igjen.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Salg");
  });

  it("is called what the tile that led to it is called, in its colours, and says its own name too", async () => {
    const worn = { title: "Vår beste måned", colours: { seriesColors: { revenue: "#800020" } } };
    await visit(`/simple/a/${SLUG}`, () => answer(CAN), CONFIG, false, { worn });
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Vår beste måned");
    expect(screen.getByText(/^Svaret heter /)).toBeInTheDocument();
  });

  it("lets sending be the next thing to do once something is written", async () => {
    const { user } = await visit(`/simple/a/${SLUG}`, () => answer({ can: { ...CAN.can, share: true } }));
    const send = await screen.findByRole("button", { name: "Send" });
    const show = await screen.findByRole("button", { name: "Vis til noen" });
    expect([send, show].map((b) => b.className.includes("primary"))).toEqual([false, true]);
    await user.type(screen.getByLabelText("Spør videre eller endre"), "per år");
    expect([send, show].map((b) => b.className.includes("primary"))).toEqual([true, false]);
  });

  it("offers neither to someone who may only read", async () => {
    await visit(`/simple/a/${SLUG}`, () => answer({ can: { refresh: false, delete: false, rename: false, ask: false } }));
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByLabelText("Spør videre eller endre")).toBeNull();
    expect(screen.queryByRole("link", { name: "Del" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Mer" }));
    expect(screen.getAllByRole("menuitem").map((x) => x.textContent)).toEqual(["Legg på forsiden", "Skriv ut eller lagre som PDF", "Kontroller på nytt"]);
  });

  it("is put on a dashboard from the menu, on the one that is chosen", async () => {
    const boards = { dashboards: [{ id: "d1", title: "Oversikt", answers: [], contents: [] }], answers: [], front: null, bin: [], can: { change: true, build: true } };
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.startsWith("GET /simple/dashboards") ? { body: boards } : at.startsWith("POST /simple/dashboards/d1") ? { body: { ...boards.dashboards[0], added: "w1" } } : answer({ can: { ...CAN.can, share: true } }));
    await screen.findByRole("button", { name: "Vis til noen" });
    expect(screen.queryByRole("button", { name: "Legg på dashbord" })).toBeNull();
    await fromMenu(user, "Legg på dashbord");
    await user.click(await screen.findByRole("menuitem", { name: "Oversikt" }));
    expect(await screen.findByRole("link", { name: "Åpne dashbordet" })).toHaveAttribute("href", "/simple/d/d1");
    expect(calls.some((c) => c.at.startsWith("POST /simple/dashboards/d1"))).toBe(true);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Legg på dashbord" })).toBeNull());
  });

  it("has no chart when no period has a number", async () => {
    const empty = answer();
    empty.body.headline.periods = empty.body.headline.periods.map(([p]: [string]) => [p, null]);
    await visit(`/simple/a/${SLUG}`, () => empty);
    expect(await screen.findByRole("button", { name: "Mer" })).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("opens the rows behind a number whose customer has no name", async () => {
    const got = answer();
    const { columns, rows } = got.body.table;
    rows[0][columns.findIndex((c: { name: string }) => c.name === "customer_name")] = null;
    const { calls, user } = await visit(`/simple/a/${SLUG}`, (at) => (at.includes("/drill") ? { status: 403, body: { detail: "x" } } : got));
    await user.click(await screen.findByRole("button", { name: "Vis tallene" }));
    await user.click(screen.getAllByRole("button", { name: /raden|rader/i })[0]);
    await waitFor(() => expect(calls.some((c) => c.at.includes("/drill?") && c.at.includes("null=customer_name"))).toBe(true));
  });

  it("says in one line what the checks were against, and lists what did not pass above it", async () => {
    const checks = [
      { id: "control_a", label: "Salgsinntekter i hovedboken (konto 3000 til 3999)", status: "pass", detail: "Begge gir 10,00" },
      { id: "control_b", label: "Lønn i hovedboken (konto 5000 til 5999)", status: "fail", detail: "Avviker med 10,00" },
    ];
    const { user } = await visit(`/simple/a/${SLUG}`, () => answer({ checks, against: ["regnskapet"] }));
    const line = await screen.findByRole("button", { name: /Kontrollert mot regnskapet\. 1 kontroll stemmer, 1 kontroll stemmer ikke\./ });
    expect(screen.getByText("Avviker med 10,00")).toBeInTheDocument();
    expect(screen.getByText("Lønn i hovedboken")).toBeInTheDocument();
    expect(screen.queryByText(/konto \d/)).toBeNull();
    await user.click(line);
    expect(screen.getByText("Salgsinntekter i hovedboken (konto 3000 til 3999)")).toBeInTheDocument();
  });

  it("says what is not checked, and never that it is, and does not count that there is an answer", async () => {
    const checks = [
      { id: "answer_runs", label: "Svaret er ikke tomt", status: "pass", detail: "20 rader" },
      { id: "control_a", label: "Salg på ordrelinjene", status: "pass", detail: "Begge gir 10,00", left: "10,00" },
      { id: "sources", label: "Alle kildene er kontrollert", status: "warn", detail: "ikke kontrollert mot Tripletex", left: null },
    ];
    await visit(`/simple/a/${SLUG}`, () => answer({ checks, against: ["nettbutikken"] }));
    expect(await screen.findByText("Ikke kontrollert mot Tripletex")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Kontrollert mot nettbutikken\. 1 kontroll stemmer, 1 kontroll har en merknad\./ })).toBeInTheDocument();
    expect(screen.queryByText(/Alle kildene er kontrollert|Svaret er ikke tomt/)).toBeNull();
  });

  it("does not vouch for a number that was updated after its last check", async () => {
    const { calls } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.includes("/check") ? { status: 500, body: { detail: "x" } } : answer({ stale: true }),
    );
    expect(await screen.findByText("Ikke kontrollert etter siste oppdatering.")).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.at.includes("/check"))).toBe(true));
    expect(screen.queryByText(/kontroller stemmer/)).toBeNull();
  });

  it("says when it was checked once somebody asked for it", async () => {
    const { user } = await visit(`/simple/a/${SLUG}`, (at) =>
      at.includes("/check") ? { body: { checked_at: "2026-12-22T12:59:00+00:00", checks: fixtures.answer.checks } } : answer({ stale: false }),
    );
    await screen.findByRole("button", { name: "Mer" });
    expect(screen.queryByText(/^Kontrollert \d/)).toBeNull();
    await fromMenu(user, "Kontroller på nytt");
    expect(await screen.findByText(/^Kontrollert \d/)).toBeInTheDocument();
  });

  it("shows how a check went when its figures are not for this reader", async () => {
    await visit(`/simple/a/${SLUG}`, () => answer({ checks: [{ id: "a", label: "Alle fakturaer", status: "warn" }] }));
    expect(await screen.findByText("Alle fakturaer")).toBeInTheDocument();
    expect(screen.queryByText(/undefined/)).toBeNull();
  });

  it("says when another run holds the warehouse", async () => {
    const { user } = await visit(`/simple/a/${SLUG}`, (at) => (at.endsWith("/refresh") ? { status: 409, body: { detail: "busy" } } : answer()));
    await fromMenu(user, "Oppdater tallene");
    expect(await screen.findByText(/En annen kjøring pågår/)).toBeInTheDocument();
  });

  it("has a page for an address that points at nothing", async () => {
    await visit("/simple/a/gone");
    expect(await screen.findByRole("heading", { name: "Denne siden finnes ikke" })).toBeInTheDocument();
  });
});

describe("sources", () => {
  it("starts disconnecting the source it stands beside", async () => {
    const { calls, user } = await visit("/simple/sources", (at, init) =>
      at === "POST /wizard/sessions" ? { body: payload("choose_source") } : home()(at, init),
    );
    await user.click(await screen.findByRole("button", { name: "Mer om Eksempelfirma" }));
    await user.click(screen.getByRole("menuitem", { name: "Koble fra" }));
    expect(await screen.findByRole("heading", { name: "Hvor ligger dataene?" })).toBeInTheDocument();
    expect(calls.find((c) => c.at === "POST /wizard/sessions")!.body).toEqual({
      kind: "remove_source", locale: "nb", source: "demo_accounting",
    });
  });

  it("saves changed visibility and says so", async () => {
    const { calls, user } = await visit("/simple/sources", (at, init) => {
      if (at.startsWith("PUT")) {
        const { decisions } = JSON.parse(String(init.body));
        const tables = structuredClone(fixtures.visibility.tables);
        for (const t of tables) for (const c of t.columns) c.visible = decisions[`${t.schema}.${t.name}`][c.name];
        return { body: { tables } };
      }
      return at.includes("/visibility") ? { body: structuredClone(fixtures.visibility) } : home()(at, init);
    });
    await user.click(await screen.findByRole("button", { name: "Mer om Eksempelfirma" }));
    await user.click(screen.getByRole("menuitem", { name: "Velg hva språkmodellen får se" }));
    expect(await screen.findByRole("button", { name: "Lagre valgene" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Skjul city i demo_customer" }));
    await user.click(screen.getByRole("button", { name: "Lagre valgene" }));
    expect(await screen.findByText("Valgene er lagret.")).toBeInTheDocument();
    const put = calls.find((c) => c.at.startsWith("PUT"))!;
    expect(put.body.decisions["landing.demo_customer"].city).toBe(false);
  });

  it("saves the suggested choices as they stand", async () => {
    const suggested = structuredClone(fixtures.visibility) as { tables: { schema: string; name: string; columns: { name: string; visible: boolean; undecided?: boolean }[] }[] };
    for (const c of suggested.tables[0].columns) c.undecided = true;
    const { calls, user } = await visit("/simple/sources?columns=landing.budsjett", (at, init) =>
      at.startsWith("PUT") ? { body: structuredClone(fixtures.visibility) } : at.includes("/visibility") ? { body: suggested } : home()(at, init),
    );
    expect(await screen.findByText(/Dette er et forslag\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bruk disse valgene" }));
    expect(await screen.findByText("Valgene er lagret.")).toBeInTheDocument();
    const [table] = suggested.tables;
    expect(calls.find((c) => c.at.startsWith("PUT"))!.body.decisions[`${table.schema}.${table.name}`]).toEqual(
      Object.fromEntries(table.columns.map((c) => [c.name, c.visible])),
    );
    expect(screen.getByRole("button", { name: "Lagre valgene" })).toBeDisabled();
  });

  const LOOSE = { schema: "landing", name: "budsjett", label: "landing.budsjett", source: null, columns: 4, undecided: 3 };
  const withTables = (can_decide: boolean): Handler => (at, init) =>
    at === "GET /simple/tables"
      ? { body: { can_decide, tables: [LOOSE, { schema: "landing", name: "demo_customer", source: "demo_accounting", columns: 9, undecided: 0 }] } }
      : home()(at, init);

  it("lists tables loaded outside the view, with the same choice", async () => {
    const { calls, user } = await visit("/simple/sources", (at, init) =>
      at.includes("/visibility") ? { body: structuredClone(fixtures.visibility) } : withTables(true)(at, init),
    );
    expect(await screen.findByRole("heading", { name: "Andre tabeller" })).toBeInTheDocument();
    expect(screen.getByText("3 av 4 kolonner er ikke vurdert og er skjult")).toBeInTheDocument();
    expect(screen.queryByText("landing.demo_customer")).toBeNull();
    await user.click(screen.getByRole("link", { name: "Velg hva språkmodellen får se i landing.budsjett" }));
    expect(await screen.findByRole("heading", { name: /fra landing\.budsjett/ })).toBeInTheDocument();
    expect(calls.some((c) => c.at.startsWith("GET /simple/sources/landing.budsjett/visibility"))).toBe(true);
  });

  it("offers no choice to someone who may not make it", async () => {
    await visit("/simple/sources", withTables(false));
    expect(await screen.findByText("landing.budsjett")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /i landing\.budsjett/ })).toBeNull();
  });

  it("says under a question which tables have undecided columns", async () => {
    const goal = { ...structuredClone(payload("choose_source")) };
    goal.session.kind = "new_question";
    goal.step.state = "goal";
    await visit(`/simple/new/${goal.session.id}`, (at, init) =>
      at.startsWith("GET /wizard") ? { body: goal } : withTables(true)(at, init),
    );
    expect((await screen.findByText(/Det gjelder landing\.budsjett\./)).closest(".sv-page")).not.toBeNull();
    expect(screen.getByRole("link", { name: "Velg hva språkmodellen får se" })).toHaveAttribute(
      "href", "/simple/sources?columns=landing.budsjett",
    );
  });

  it("shows a refusal in the server's words", async () => {
    await visit("/simple/sources?columns=demo_accounting", (at, init) =>
      at.includes("/visibility") ? { status: 403, body: { detail: "Du trenger administratortilgang." } } : home()(at, init),
    );
    expect(await screen.findByText("Du trenger administratortilgang.")).toBeInTheDocument();
  });
});

describe("a source that did not load", () => {
  it("says why, and offers to load it or change the login before disconnecting", async () => {
    const [source] = fixtures.home.sources;
    const failed = { ...source, name: "tripletex", label: "Tripletex", status: "failed", has_login: true, has_tables: true, problem: "Tripletex godtok ikke nøkkelen." };
    const { calls, user } = await visit("/simple/sources", (at, init) =>
      at === "POST /wizard/sessions" ? { body: payload("choose_source") } : home({ can_load: true, sources: [failed] })(at, init),
    );
    expect(await screen.findByText("Tripletex godtok ikke nøkkelen.")).toBeInTheDocument();
    const names = screen.getAllByRole("button").map((b) => b.getAttribute("aria-label")).filter((n) => n?.includes("Tripletex"));
    expect(names).toEqual(["Mer om Tripletex", "Hent Tripletex nå", "Endre innloggingen til Tripletex"]);
    await user.click(screen.getByRole("button", { name: "Mer om Tripletex" }));
    expect(screen.getAllByRole("menuitem").map((x) => x.textContent)).toEqual(["Se hva som kom inn", "Velg tabeller", "Velg hva språkmodellen får se", "Gi nytt navn", "Koble fra"]);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Hent Tripletex nå" }));
    expect(calls.find((c) => c.at === "POST /wizard/sessions")!.body).toEqual({ kind: "load_source", locale: "nb", source: "tripletex" });
  });
});

describe("settings", () => {
  const SETTINGS = {
    can_manage: true,
    logins: true,
    people: [{ username: "kari", name: "Kari", may: "connect", simple_only: false }],
    model: { provider: "agent", name: "Claude Code", ready: true, own_sign_in: true },
    usage: { month: "2026-12", questions: 12, tokens: 250000, cap: 1000000, cap_reached: false },
  };
  const at = (settings: unknown, invite?: Handler): Handler => (url, init) =>
    url === "GET /simple/settings" ? { body: settings } : url.startsWith("POST /simple/people") && invite ? invite(url, init) : home()(url, init);

  const RULES = {
    words: [{ word: "Forfalt", means: "Ikke betalt 14 dager etter forfall" }],
    groups: [{ name: "Personalkostnader", accounts: "5000-5999" }],
    accounts: [{ number: 3000, name: "Salgsinntekt" }, { number: 5000, name: "Lønn" }, { number: 5400, name: "Arbeidsgiveravgift" }],
    can_change: true,
    can_manage: true,
    house: { smallest_group: 5, plan_first: false, week_starts: 0 },
    other_weeks: [] as { slug: string; title: string }[],
    locked: { month: null, by: null, at: null, months: ["2026-11", "2026-10"] },
  };
  const rules = (over = {}): Handler => (url, init) => (url.startsWith("GET /simple/rules") ? { body: { ...RULES, ...over } } : home()(url, init));

  it("keeps the company's own rules, and says at the line what is wrong with one", async () => {
    let wrong = true;
    const { calls, user } = await visit("/simple/rules", (url, init) => {
      if (!url.startsWith("PUT /simple/rules")) return rules()(url, init);
      const { words, groups } = JSON.parse(String(init?.body));
      return wrong ? { status: 400, body: { field_errors: { "groups.1.accounts": "Konto 5400 er også i Personalkostnader. Den kan bare være ett sted." } } } : { body: { words, groups } };
    });
    await user.click(await screen.findByRole("button", { name: "2 kontoer i regnskapet" }));
    expect(screen.getByText("5400 Arbeidsgiveravgift")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Kontoer uten gruppe: 1" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lagre" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Legg til en gruppe" }));
    await user.type(screen.getAllByLabelText("Gruppe")[1], "Avgifter");
    await user.type(screen.getAllByLabelText("Kontoer")[1], "5400");
    await user.click(screen.getByRole("button", { name: "Lagre" }));
    expect(await screen.findByText(/Konto 5400 er også i/)).toBeInTheDocument();
    wrong = false;
    await user.click(screen.getByRole("button", { name: "Ta bort Avgifter" }));
    await user.click(screen.getByRole("button", { name: "Ta bort Forfalt" }));
    await user.click(screen.getByRole("button", { name: "Lagre" }));
    expect(await screen.findByText(/Reglene gjelder fra neste spørsmål/)).toBeInTheDocument();
    expect(calls.filter((c) => c.at.startsWith("PUT")).pop()!.body).toEqual({ words: [], groups: RULES.groups });
  });

  it("keeps the choice about Git folded away, and shows it only where there is a repository", async () => {
    const { calls, user } = await visit("/simple/rules", (url, init) =>
      url.startsWith("PUT /simple/settings/house") ? { body: { ...RULES.house, commit_answers: false } } : rules({ can_manage: true, in_git: true })(url, init),
    );
    const fold = await screen.findByRole("button", { name: "For den som vedlikeholder havn" });
    expect(screen.queryByLabelText("Når et svar lagres")).toBeNull();
    await user.click(fold);
    await user.selectOptions(screen.getByLabelText("Når et svar lagres"), "self");
    await waitFor(() => expect(calls.find((c) => c.at.startsWith("PUT /simple/settings/house"))?.body).toEqual({ commit_answers: false }));
  });

  it("lets everybody read the rules, and only those who may change answers change them", async () => {
    await visit("/simple/rules", rules({ can_change: false, can_manage: false }));
    expect(await screen.findByText("Ikke betalt 14 dager etter forfall")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText("Låste måneder")).toBeNull();
  });

  it("lets the week begin on another day, and names the answers that do not follow", async () => {
    let starts = 0;
    const { calls, user } = await visit("/simple/rules", (url, init) => {
      if (url.startsWith("PUT /simple/settings/house")) starts = JSON.parse(String(init?.body)).week_starts;
      return url.startsWith("PUT")
        ? { body: { week_starts: starts } }
        : rules({ house: { ...RULES.house, week_starts: starts }, other_weeks: starts ? [{ slug: "best", title: "Ukens bestselger" }] : [] })(url, init);
    });
    const field = await screen.findByLabelText("Uken begynner på");
    expect(within(field).getAllByRole("option").map((o) => o.textContent)[0]).toBe("mandag");
    await user.selectOptions(field, "lørdag");
    expect(await screen.findByRole("link", { name: "Ukens bestselger" })).toHaveAttribute("href", "/simple/a/best");
    expect(calls.find((c) => c.at.startsWith("PUT"))!.body).toEqual({ week_starts: 5 });
  });

  it("locks months, and says what opening them does", async () => {
    const { calls, user } = await visit("/simple/rules", (url, init) => {
      if (!url.startsWith("PUT /simple/settings/locked")) return rules()(url, init);
      return { body: { ...RULES.locked, ...JSON.parse(String(init?.body)), by: "ingrid", at: "2026-12-10T06:00:00" } };
    });
    const field = await screen.findByLabelText("Lås til og med");
    await user.selectOptions(field, "2026-10");
    await user.click(screen.getByRole("button", { name: "Lås til og med oktober 2026" }));
    expect(await screen.findByText("Lagret. Det gjelder for alle.")).toBeInTheDocument();
    await user.selectOptions(field, "none");
    expect(screen.getByText(/får tallene slik de er i regnskapet nå/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Lås opp" }));
    await waitFor(() => expect(calls.filter((c) => c.at.startsWith("PUT")).map((c) => c.body)).toEqual([{ month: "2026-10" }, { month: null }]));
  });

  it("changes the language for this browser alone", async () => {
    const { user } = await visit("/simple/settings", at({ can_manage: false }));
    await user.selectOptions(await screen.findByLabelText("Språk"), "en");
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("en");
    expect(localStorage.getItem("havn_simple_locale")).toBe("en");
    expect(screen.queryByRole("heading", { name: "People" })).toBeNull();
  });

  it("shows a number havn chose until somebody takes it away", async () => {
    const number = { from: "shop", start: "2026-12-26", end: "2026-12-27", value: 43210.4, unit: "kr", yesterday: true };
    const { calls, user } = await visit("/simple", (url, init) =>
      url.startsWith("DELETE") ? { body: { status: "ok" } } : home({ answers: [], first_number: number })(url, init),
    );
    expect(await screen.findByRole("heading", { name: "Salg i nettbutikken i går" })).toBeInTheDocument();
    expect(screen.getByText(/^43\s210/)).toHaveTextContent(/^43\s210 kr$/);
    expect(screen.getByText(/2026, uten mva$/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Ta bort" }));
    await waitFor(() => expect(screen.queryByText("Salg i nettbutikken i går")).toBeNull());
    expect(calls.some((c) => c.at.startsWith("DELETE /simple/first-number"))).toBe(true);
  });

  it("shows an answer that is a table as its names and numbers", async () => {
    const first = (await home()("GET /simple/home", undefined as never)) as { body: { answers: Record<string, unknown>[] } };
    const card = {
      ...first.body.answers[0],
      title: "Dette taper vi på",
      chart: { type: "table" },
      headline: { ...(first.body.answers[0].headline as object), metric: "loss", grain: null, period: null, value: 200, unit: "kr", picture: null, lead: { label: "Drill", value: 120 },
        opening: { rows: [{ label: "Drill", value: -120, text: "−120 kr" }, { label: "Lim", value: -80, text: "−80 kr" }], about: null, rest: "16 andre går i pluss.",
          where: "Siden desember 2024." } },
      preview: { columns: ["product", "loss"], rows: [["Drill", 120], ["Lim", 80]] },
    };
    await visit("/simple", home({ answers: [card] }));
    const list = await screen.findByRole("table", { name: "Dette taper vi på" });
    expect(within(list).getAllByRole("row").map((r) => r.textContent!.replace(/\s/g, " "))).toEqual(["Drill−120 kr", "Lim−80 kr"]);
    // The same words as on its own page, and no sum of them all.
    expect(screen.getByText("16 andre går i pluss. Siden desember 2024.")).toBeInTheDocument();
    expect(screen.queryByText(/200/)).toBeNull();
  });

  it("says at the first question whom it goes to, and not again", async () => {
    const line = /Spørsmålet sendes til Claude, fra Anthropic/;
    await visit("/simple", home({ recent: [], claude: true }));
    expect(await screen.findByText(line)).toBeInTheDocument();
    cleanup();
    await visit("/simple", home({ recent: [{ id: "ws_1", text: "hva taper vi penger på", at: "2026-12-28T10:00:00", slug: null }], claude: true }));
    expect(await screen.findByText("Dette har du spurt om før")).toBeInTheDocument();
    expect(screen.queryByText(line)).toBeNull();
  });

  it("says a day in words, with the days before behind a line", async () => {
    const first = (await home()("GET /simple/home", undefined as never)) as { body: { answers: Record<string, unknown>[] } };
    const [card] = first.body.answers.filter((a) => a.headline);
    const said = { ...card, headline: { ...(card.headline as object), opening: null, than_usual: "300 kr mer enn en vanlig mandag. Forrige mandag: 900 kr." } };
    const { user } = await visit("/simple", home({ answers: [said] }));
    expect(await screen.findByText(/Forrige mandag: 900 kr/)).toBeInTheDocument();
    const days = screen.getByRole("button", { name: "Dagene før" });
    expect(days).toHaveAttribute("aria-expanded", "false");
    await user.click(days);
    expect(days).toHaveAttribute("aria-expanded", "true");
  });

  it("follows that very number without a question, and shows it beside the answers", async () => {
    const number = { from: "shop", start: "2026-12-26", end: "2026-12-27", value: 43210.4, unit: "kr", yesterday: true };
    let followed = false;
    const { calls, user } = await visit("/simple", (url, init) => {
      if (url.startsWith("POST /simple/first-number")) {
        followed = true;
        return { body: { slug: "salg-per-dag" } };
      }
      return home({ first_number: followed ? null : number })(url, init);
    });
    await user.click(await screen.findByRole("button", { name: "Følg dette tallet" }));
    await waitFor(() => expect(screen.queryByText("Salg i nettbutikken i går")).toBeNull());
    expect(calls.filter((c) => c.at.startsWith("POST")).map((c) => c.at.split("?")[0])).toEqual(["POST /simple/first-number"]);
  });

  it("lets an administrator have every plan first", async () => {
    const { calls, user } = await visit("/simple/rules", (url, init) =>
      url.startsWith("PUT /simple/settings/house") ? { body: { smallest_group: 5, plan_first: true } } : rules()(url, init),
    );
    const field = await screen.findByLabelText(/Vis planen/);
    expect(field).toHaveValue("beside");
    await user.selectOptions(field, "before");
    expect(await screen.findByText("Lagret. Det gjelder for alle.")).toBeInTheDocument();
    expect(field).toHaveValue("before");
    expect(calls.find((c) => c.at.startsWith("PUT"))!.body).toEqual({ plan_first: true });
  });

  it("keeps the smallest group that is shown, and offers to save only a new one", async () => {
    const { calls, user } = await visit("/simple/rules", (url, init) =>
      url.startsWith("PUT /simple/settings/house") ? { body: { smallest_group: 3 } } : rules()(url, init),
    );
    const field = await screen.findByLabelText(/Minste gruppe som vises/);
    expect(screen.queryByRole("button", { name: "Lagre" })).toBeNull();
    await user.clear(field);
    await user.type(field, "3");
    await user.click(screen.getByRole("button", { name: "Lagre" }));
    expect(await screen.findByText("Lagret. Det gjelder for alle.")).toBeInTheDocument();
    expect(calls.find((c) => c.at.startsWith("PUT"))!.body).toEqual({ smallest_group: 3 });
    expect(screen.queryByRole("button", { name: "Lagre" })).toBeNull();
  });

  it("invites a person, and shows the password once", async () => {
    const { calls, user } = await visit("/simple/settings", at(SETTINGS, () => ({ body: { username: "ola", password: "abcd-efgh-jkmn-pqrs" } })));
    expect(await screen.findByText("Spørsmålene går til Claude, fra Anthropic.")).toBeInTheDocument();
    expect(screen.getByText(/12 spørsmål i desember 2026\. Spørsmålene er med i abonnementet/)).toBeInTheDocument();
    expect(screen.queryByText(/tokens/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Hvor mye som er brukt" }));
    expect(screen.getByText(/tokens brukt i desember 2026, 25 %/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Brukernavn"), "ola");
    await user.click(screen.getByRole("button", { name: "Lag innlogging" }));
    expect(await screen.findByLabelText("Passord")).toHaveValue("abcd-efgh-jkmn-pqrs");
    expect(calls.find((c) => c.at.startsWith("POST /simple/people"))!.body).toEqual({ name: "", username: "ola", may: "ask", simple_only: true });
  });

  it("says who reads what is hidden from the others, where the choice is made", async () => {
    const people = [...SETTINGS.people, { username: "ola", name: "Ola", may: "see", simple_only: false, code: true }, { username: "eva", name: "Eva", may: "ask", simple_only: false, code: true }, { username: "nils", name: "Nils", may: "ask", simple_only: false, code: false }];
    const { user } = await visit("/simple/settings", at({ ...SETTINGS, people }));
    const row = async (name: string) => (await screen.findByText(name)).closest("li")!;
    expect((await row("Eva")).textContent).toContain("Kan også se det som er skjult");
    expect((await row("Ola")).textContent).not.toContain("skjult");
    expect((await row("Nils")).textContent).not.toContain("skjult");
    // The choice counts at once, so it is said before it is made.
    await user.click(screen.getByRole("button", { name: "Hva kan Ola gjøre?" }));
    expect((await row("Ola")).textContent).toContain("Den som kan stille spørsmål og åpne ingeniørvisningen, kan kjøre kode der");
    const form = screen.getByRole("button", { name: "Lag innlogging" }).closest("form")!;
    expect(form.textContent).not.toContain("skjult");
    await user.click(within(form).getByRole("checkbox"));
    expect(form.textContent).toContain("kan kjøre kode der og også se tall og navn som er skjult");
  });

  it("changes what somebody else may do", async () => {
    const people = [...SETTINGS.people, { username: "ola", name: "Ola", may: "ask", simple_only: true }];
    const { calls, user } = await visit("/simple/settings", (url, init) =>
      url === "PUT /simple/people/ola" ? { body: { status: "updated" } } : at({ ...SETTINGS, people })(url, init));
    await user.click(await screen.findByRole("button", { name: "Hva kan Ola gjøre?" }));
    await user.selectOptions(screen.getByLabelText("Hva kan Ola gjøre?"), "see");
    expect(await screen.findByText("Endret. Det gjelder fra nå.")).toBeInTheDocument();
    expect(calls.find((c) => c.at === "PUT /simple/people/ola")!.body).toEqual({ may: "see" });
  });

  it("takes away somebody's login after a question", async () => {
    const people = [...SETTINGS.people, { username: "ola", name: "Ola", may: "ask", simple_only: true }];
    const { calls, user } = await visit("/simple/settings", (url, init) =>
      url === "DELETE /simple/people/ola" ? { body: { status: "deleted" } } : at({ ...SETTINGS, people })(url, init));
    await user.click(await screen.findByRole("button", { name: "Hva kan Ola gjøre?" }));
    await user.click(screen.getByRole("button", { name: "Ta bort innloggingen til Ola" }));
    expect(screen.getByText(/kan ikke logge inn lenger/)).toBeInTheDocument();
    expect(calls.some((c) => c.at.startsWith("DELETE"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Ta bort" }));
    expect(calls.some((c) => c.at === "DELETE /simple/people/ola")).toBe(true);
  });

  it("says what is missing before a password or a login is made", async () => {
    const { calls, user } = await visit("/simple/settings", at(SETTINGS));
    await user.click(await screen.findByRole("button", { name: "Lagre nytt passord" }));
    expect(screen.getByText("Skriv passordet du har nå.")).toBeInTheDocument();
    expect(screen.getByText("Skriv det nye passordet.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Lag innlogging" }));
    expect(screen.getByText("Skriv et brukernavn.")).toBeInTheDocument();
    expect(calls.some((c) => c.at.startsWith("PUT") || c.at.startsWith("POST"))).toBe(false);
  });

  it("changes your own password", async () => {
    let wrong = true;
    const handler: Handler = (url, init) => {
      if (!url.startsWith("PUT /simple/password")) return at({ can_manage: false, logins: true })(url, init);
      return wrong ? { status: 400, body: { field_errors: { current: "Dette er ikke passordet du har nå." } } } : { body: { status: "updated" } };
    };
    const { calls, user } = await visit("/simple/settings", handler);
    await user.type(await screen.findByLabelText("Passordet du har nå"), "gammelt");
    await user.type(screen.getByLabelText("Nytt passord"), "mye bedre{Enter}");
    expect(await screen.findByText("Dette er ikke passordet du har nå.")).toBeInTheDocument();
    wrong = false;
    await user.click(screen.getByRole("button", { name: "Lagre nytt passord" }));
    expect(await screen.findByText(/Passordet er byttet/)).toBeInTheDocument();
    expect(calls.filter((c) => c.at.startsWith("PUT /simple/password")).pop()!.body).toEqual({ current: "gammelt", new: "mye bedre" });
    expect(screen.getByLabelText("Nytt passord")).toHaveValue("");
  });

  it("puts a refusal at the field, and says when there are no logins", async () => {
    const { user } = await visit("/simple/settings", at(SETTINGS, () => ({ status: 400, body: { field_errors: { username: "kari er i bruk." } } })));
    await user.type(await screen.findByLabelText("Brukernavn"), "kari{Enter}");
    expect(await screen.findByText("kari er i bruk.")).toBeInTheDocument();
    cleanup();
    vi.resetModules();
    await visit("/simple/settings", at({ ...SETTINGS, logins: false }));
    expect(await screen.findByText(/uten innlogging/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lag innlogging" })).toBeNull();
  });
});

describe("the shell", () => {
  it("asks for a login when the server has users", async () => {
    window.history.replaceState(null, "", "/simple");
    serve((at) => {
      if (at === "GET /simple/config") return { body: CONFIG };
      if (at === "GET /auth/status") return { body: { auth_enabled: true, needs_setup: false } };
      return { status: 401, body: {} };
    });
    const { default: SimpleApp } = await import("../SimpleApp");
    const { AuthProvider: Auth } = await import("../../AuthContext");
    render(
      <Auth>
        <SimpleApp />
      </Auth>,
    );
    expect(await screen.findByRole("form", { name: "Logg inn" })).toBeInTheDocument();
  });

  it("signs out from the menu, and asks for the sign-in again", async () => {
    localStorage.setItem("havn_token", "t");
    const { user } = await visit(
      "/simple/settings",
      (at) =>
        at === "GET /auth/me"
          ? { body: { username: "kari", role: "admin", display_name: "Kari Nordmann" } }
          : at === "GET /simple/settings"
            ? { body: { can_manage: false } }
            : { status: 404, body: {} },
      CONFIG,
      true,
    );
    await user.click(await screen.findByRole("button", { name: "Kari Nordmann" }));
    expect(screen.getByRole("menu")).toHaveTextContent("Kan koble til datakilder og invitere andre");
    await user.click(screen.getByRole("menuitem", { name: "Logg ut" }));
    expect(await screen.findByRole("form", { name: /Logg inn|Sign in/ })).toBeInTheDocument();
    expect(localStorage.getItem("havn_token")).toBeNull();
    expect(window.location.pathname).toBe("/simple");
  });

  it("has no sign-out where nobody signs in", async () => {
    const { user } = await visit("/simple/settings", (at) => (at === "GET /simple/settings" ? { body: { can_manage: false } } : { status: 404, body: {} }));
    await user.click(await screen.findByRole("button", { name: "Meny" }));
    expect(screen.queryByRole("menuitem", { name: /^Logg ut/ })).toBeNull();
  });

  it("links to the engineer view only for an account that may open it", async () => {
    const as = async (attributes: Record<string, unknown>) => {
      localStorage.setItem("havn_token", "t");
      const { calls, user } = await visit(
        "/simple",
        (at, init) => (at === "GET /auth/me" ? { body: { username: "kari", role: "admin", attributes } } : home()(at, init)),
        CONFIG,
        true,
      );
      await screen.findByRole("link", { name: /Omsetning per kunde per måned/ });
      // Asked once, when the page opened: the shell reads what the sign-in check was told.
      expect(calls.filter((c) => c.at === "GET /auth/me")).toHaveLength(1);
      await user.click(screen.getByRole("button", { name: "kari" }));
    };
    await as({ region: "nord" });
    expect(await screen.findByRole("menuitem", { name: /^Ingeniørvisning/ })).toBeInTheDocument();
    expect(localStorage.getItem("havn_view")).toBeNull();
    cleanup();
    vi.resetModules();
    await as({ simple_only: true });
    await waitFor(() => expect(localStorage.getItem("havn_view")).toBe("simple"));
    expect(screen.queryByRole("menuitem", { name: /^Ingeniørvisning/ })).toBeNull();
  });

  it("follows the device until somebody has chosen, and says when the device decides the colours", async () => {
    const asks = (on: string) => (query: string) => ({ matches: query.includes(on), addEventListener: () => {}, removeEventListener: () => {} });
    vi.stubGlobal("matchMedia", asks("prefers-color-scheme: dark"));
    const { user } = await visit("/simple", home());
    await user.click(await screen.findByRole("button", { name: "Meny" }));
    expect(screen.getByRole("menuitem", { name: "Bytt til lys" })).toBeInTheDocument();
    cleanup();
    vi.resetModules();
    vi.stubGlobal("matchMedia", asks("forced-colors"));
    const again = await visit("/simple/settings", (at) => (at === "GET /simple/settings" ? { body: { can_manage: false } } : { status: 404, body: {} }));
    expect(await screen.findByText(/Enheten har høy kontrast på/)).toBeInTheDocument();
    await again.user.click(screen.getByRole("button", { name: "Meny" }));
    expect(screen.queryByRole("menuitem", { name: /^Bytt til/ })).toBeNull();
  });

  it("slides the bars away for somebody reading downwards, and back", async () => {
    await visit("/simple", home());
    const page = (await screen.findByRole("banner")).parentElement!;
    Object.defineProperty(document.documentElement, "scrollHeight", { configurable: true, value: 5000 });
    const to = (y: number) => {
      Object.defineProperty(window, "scrollY", { configurable: true, value: y });
      window.dispatchEvent(new Event("scroll"));
    };
    to(300);
    expect(page).toHaveAttribute("data-away");
    to(200);
    expect(page).not.toHaveAttribute("data-away");
    to(4990);
    expect(page).not.toHaveAttribute("data-away");
    to(0);
  });

  it("keeps what the page asked for while it opened, and forgets it when the sign-in ends", async () => {
    localStorage.setItem("havn_token", "t");
    await visit(
      "/simple",
      (at, init) => (at === "GET /auth/me" ? { body: { username: "kari", role: "admin", attributes: {} } } : home()(at, init)),
      CONFIG,
      true,
    );
    await screen.findByRole("link", { name: /Omsetning per kunde per måned/ });
    const { seen, homeKey } = await import("../seen");
    expect(seen.has(homeKey("nb"))).toBe(true);
    act(() => {
      window.dispatchEvent(new Event("havn_auth_required"));
    });
    expect(await screen.findByRole("form", { name: "Logg inn" })).toBeInTheDocument();
    expect(seen.has(homeKey("nb"))).toBe(false);
  });

  it("says how to turn it on when it is off", async () => {
    const { calls } = await visit("/simple", undefined, { ...CONFIG, enabled: false });
    expect(await screen.findByText(/simple_view.enabled/)).toBeInTheDocument();
    expect(calls.some((c) => c.at.startsWith("GET /simple/home"))).toBe(false);
  });
});
