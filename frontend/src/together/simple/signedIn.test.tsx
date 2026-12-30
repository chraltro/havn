import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, configure, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Handler } from "../../simple/test/helpers";
import { fixtures, serve } from "../../simple/test/helpers";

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
  const { default: SimpleApp } = await import("../../simple/SimpleApp");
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
    const { default: SimpleApp } = await import("../../simple/SimpleApp");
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

  it("keeps what the page asked for while it opened, and forgets it when the sign-in ends", async () => {
    localStorage.setItem("havn_token", "t");
    await visit(
      "/simple",
      (at, init) => (at === "GET /auth/me" ? { body: { username: "kari", role: "admin", attributes: {} } } : home()(at, init)),
      CONFIG,
      true,
    );
    await screen.findByRole("link", { name: /Omsetning per kunde per måned/ });
    const { seen, homeKey } = await import("../../simple/seen");
    expect(seen.has(homeKey("nb"))).toBe(true);
    act(() => {
      window.dispatchEvent(new Event("havn_auth_required"));
    });
    expect(await screen.findByRole("form", { name: "Logg inn" })).toBeInTheDocument();
    expect(seen.has(homeKey("nb"))).toBe(false);
  });
});

describe("an answer", () => {
  const CAN = { can: { refresh: true, delete: true, rename: true, ask: true } };
  const answer = (over = {}) => ({ body: { ...structuredClone(fixtures.answer), ...over } });

  it("lets sending be the next thing to do once something is written", async () => {
    const { user } = await visit(`/simple/a/${SLUG}`, () => answer({ can: { ...CAN.can, share: true } }));
    const send = await screen.findByRole("button", { name: "Send" });
    const show = await screen.findByRole("button", { name: "Vis til noen" });
    expect([send, show].map((b) => b.className.includes("primary"))).toEqual([false, true]);
    await user.type(screen.getByLabelText("Spør videre eller endre"), "per år");
    expect([send, show].map((b) => b.className.includes("primary"))).toEqual([true, false]);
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
});
