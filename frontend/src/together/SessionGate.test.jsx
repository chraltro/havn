import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const kari = { username: "kari", role: "editor", attributes: {} };
let tokens;
let calls;

beforeEach(() => {
  vi.resetModules();
  localStorage.clear();
  localStorage.setItem("havn_token", "one");
  window.history.replaceState(null, "", "/build");
  tokens = new Set(["one"]);
  calls = [];
  vi.stubGlobal("fetch", async (url, init = {}) => {
    const at = `${init.method || "GET"} ${String(url).replace(/^.*\/api/, "")}`;
    const token = (init.headers?.Authorization ?? "").replace("Bearer ", "");
    calls.push({ at, token, body: init.body });
    const say = (body, status = 200) => new Response(JSON.stringify(body), { status });
    if (at === "GET /simple/config") return say({ enabled: false, default_view: "engineer", locale: "en" });
    if (at === "GET /auth/status") return say({ auth_enabled: true, needs_setup: false });
    if (at === "POST /auth/login") {
      tokens.add("two");
      return say({ token: "two", username: "kari" });
    }
    if (!tokens.has(token)) return say({ detail: "Authentication required" }, 401);
    return say(at === "GET /auth/me" ? kari : { status: "saved" });
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("a session that ends while somebody writes costs them neither the text nor the save", async () => {
  const { useState } = await import("react");
  const { api, request } = await import("../api");
  const { AuthProvider, useAuth } = await import("../AuthContext");
  const { default: SessionGate } = await import("../SessionGate");
  function Editor() {
    const [text, setText] = useState("");
    const [said, setSaid] = useState("");
    const save = () => request("/files/a.sql", { method: "PUT", body: text }).then((r) => setSaid(r.status), (e) => setSaid(e.message));
    return (
      <>
        <textarea aria-label="Model" value={text} onChange={(e) => setText(e.target.value)} />
        <button onClick={save}>Save</button>
        <output>{said}</output>
      </>
    );
  }
  function Page() {
    return useAuth().authChecked ? <SessionGate><Editor /></SessionGate> : null;
  }
  render(<AuthProvider><Page /></AuthProvider>);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Model"), "select 1");
  tokens.clear();
  await user.click(screen.getByRole("button", { name: "Save" }));

  expect(await screen.findByText(/You were signed out/)).toBeInTheDocument();
  expect(screen.getByLabelText("Username")).toHaveValue("kari");
  // A page that asks every few seconds asks once when its reader is back.
  const reads = [api.listTables(), api.listTables(), api.listTables()];
  await user.type(screen.getByLabelText("Password"), "a-long-password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));

  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("saved"));
  await Promise.all(reads);
  expect(screen.queryByLabelText("Password")).toBeNull();
  expect(screen.getByLabelText("Model")).toHaveValue("select 1");
  expect(calls.filter((c) => c.at === "PUT /files/a.sql").map((c) => [c.token, c.body])).toEqual([["one", "select 1"], ["two", "select 1"]]);
  expect(calls.filter((c) => c.at === "GET /tables")).toHaveLength(1);
});
