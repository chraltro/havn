import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const SIMPLE_NB = { enabled: true, default_view: "simple", locale: "nb" };
const PLAIN = { enabled: false, default_view: "engineer", locale: "nb" };

let calls;

/** The login page of a server with this simple-view config, auth status and answers. */
async function open(config, status, answers = {}) {
  vi.resetModules();
  calls = [];
  vi.stubGlobal("fetch", async (url, init = {}) => {
    const at = `${init.method || "GET"} ${String(url).replace(/^.*\/api/, "")}`;
    calls.push({ at, body: init.body ? JSON.parse(init.body) : undefined });
    const given = answers[at] ?? {
      "GET /simple/config": { body: config },
      "GET /auth/status": { body: { auth_enabled: true, ...status } },
      "GET /auth/me": { body: { username: "kari", role: "editor", display_name: "Kari", attributes: {} } },
    }[at];
    return new Response(JSON.stringify(given.body), { status: given.status ?? 200 });
  });
  const { AuthProvider, useAuth } = await import("../AuthContext");
  const { default: LoginPage } = await import("./LoginPage");
  function Gate() {
    const auth = useAuth();
    if (!auth.authChecked) return null;
    return auth.authRequired ? <LoginPage onLogin={auth.handleLogin} needsSetup={auth.needsSetup} left={auth.left} /> : <p>inside as {auth.currentUser.role}<button onClick={auth.handleLogout}>Leave</button></p>;
  }
  render(<AuthProvider><Gate /></AuthProvider>);
  await screen.findByRole("form");
}

const token = { body: { token: "t", username: "kari", role: "admin" } };

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "/simple");
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("the login page", () => {
  it("is in English without a code field on an ordinary server", async () => {
    await open(PLAIN, { needs_setup: true }, { "POST /auth/setup": token });
    expect(screen.getByPlaceholderText("At least 8 characters")).toBeInTheDocument();
    const user = userEvent.setup();
    expect(screen.getByRole("form", { name: "Create admin account" })).toBeInTheDocument();
    expect(screen.queryByLabelText(/code/i)).toBeNull();
    await user.type(screen.getByLabelText("Username"), "kari");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/inside as editor/)).toBeInTheDocument();
    expect(calls.find((c) => c.at === "POST /auth/setup").body).toEqual({ username: "kari", password: "a-long-password", display_name: "kari" });
  });

  it("says that one is signed out, to whoever just left", async () => {
    await open(PLAIN, { needs_setup: false }, { "POST /auth/login": token, "POST /auth/logout": { body: {} } });
    expect(screen.queryByText("You are signed out.")).toBeNull();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "kari");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("button", { name: "Leave" }));
    expect(await screen.findByText("You are signed out.")).toBeInTheDocument();
  });

  it.each([
    [{ ...SIMPLE_NB, default_view: "engineer" }],
    [{ ...SIMPLE_NB, locale: "en" }],
    [{ ...SIMPLE_NB, enabled: false }],
  ])("stays English for %o", async (config) => {
    window.history.replaceState(null, "", "/build");
    await open(config, { needs_setup: false });
    expect(screen.getByRole("form", { name: "Sign in" })).toBeInTheDocument();
  });

  it("asks for the setup code, and says in Norwegian that it is wrong", async () => {
    const answers = { "POST /auth/setup": { status: 403, body: { detail: "The setup code is missing or wrong" } } };
    await open(SIMPLE_NB, { needs_setup: true, setup_code_required: true }, answers);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Brukernavn"), "kari");
    await user.type(screen.getByLabelText("Passord"), "a-long-password");
    const create = screen.getByRole("button", { name: "Opprett konto" });
    await user.click(create);
    expect(screen.getByLabelText("Oppsettskode")).toHaveFocus();
    expect(calls.some((c) => c.at.startsWith("POST"))).toBe(false);
    await user.type(screen.getByLabelText("Oppsettskode"), " feil-kode ");
    await user.click(create);
    expect(await screen.findByRole("alert")).toHaveTextContent("Oppsettskoden stemmer ikke.");
    expect(calls.at(-1).body.setup_code).toBe("feil-kode");
    answers["POST /auth/setup"] = token;
    await user.click(create);
    expect(await screen.findByText(/inside as editor/)).toBeInTheDocument();
  });

  it("is in Norwegian on an address in the simple view, whichever view the server opens with", async () => {
    await open({ ...SIMPLE_NB, default_view: "engineer" }, { needs_setup: false });
    expect(screen.getByRole("form", { name: "Logg inn" })).toBeInTheDocument();
  });

  it("says in English that the password is wrong, and ends no session", async () => {
    window.history.replaceState(null, "", "/build");
    await open(PLAIN, { needs_setup: false }, { "POST /auth/login": { status: 401, body: { detail: "Invalid credentials" } } });
    const ended = vi.fn();
    window.addEventListener("havn_auth_required", ended);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "kari");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong username or password.");
    expect(ended).not.toHaveBeenCalled();
    window.removeEventListener("havn_auth_required", ended);
  });

  it("shows what is typed when asked, and says what to do with a forgotten password", async () => {
    await open(SIMPLE_NB, { needs_setup: false });
    const user = userEvent.setup();
    const field = screen.getByLabelText("Passord");
    await user.type(field, "hemmelig");
    expect(field).toHaveAttribute("type", "password");
    await user.click(screen.getByRole("button", { name: "Vis passordet" }));
    expect(field).toHaveAttribute("type", "text");
    expect(field).toHaveValue("hemmelig");
    await user.click(screen.getByRole("button", { name: "Skjul passordet" }));
    expect(field).toHaveAttribute("type", "password");
    expect(screen.getByText("Glemt passordet? En administrator kan gi deg et nytt.")).toBeInTheDocument();
  });

  it("says in Norwegian that the password is wrong", async () => {
    await open(SIMPLE_NB, { needs_setup: false }, { "POST /auth/login": { status: 401, body: { detail: "Invalid credentials" } } });
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Brukernavn"), "kari");
    await user.type(screen.getByLabelText("Passord"), "feil");
    await user.click(screen.getByRole("button", { name: "Logg inn" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Feil brukernavn eller passord."));
  });
});
