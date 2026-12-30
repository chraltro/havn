import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Kept, request, sawDashboard } from "../../api";
import ClashDialog from "../clash";

const CLASH = {
  changes: [{ what: "title", of: null, theirs: "Salg", yours: "Omsetning" }, { what: "config.colors", of: null, theirs: {}, yours: {} }, { what: "config.legend", of: null, theirs: {}, yours: {} }],
  who: "Geir",
  at: null,
  token: "7",
};

/** A server that says somebody else came first, until it is told to write anyway. */
function server() {
  const calls: Record<string, string>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
    const h = init.headers as Record<string, string>;
    calls.push(h);
    if (h["X-Havn-Over"] === "7") return new Response(JSON.stringify({ steps: { rev: 9 } }), { status: 200 });
    return new Response(JSON.stringify({ detail: "Somebody else changed this while you had it open", clash: CLASH }), { status: 409 });
  }));
  return calls;
}
const save = () => request("/simple/dashboards/d1/tiles/t", { method: "PATCH", body: "{}" });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.documentElement.lang = "";
});

describe("two who save the same thing", () => {
  it("shows both versions, and saves the person's own when that is chosen", async () => {
    document.documentElement.lang = "nb";
    const calls = server();
    render(<ClashDialog />);
    sawDashboard("d1", { rev: 5 });
    const saved = save();
    expect(await screen.findByRole("dialog", { name: "Geir har endret dette" })).toBeInTheDocument();
    expect(screen.getByText("Fra Geir").nextSibling).toHaveTextContent("Salg");
    expect(screen.getByText("Din").nextSibling).toHaveTextContent("Omsetning");
    // Two settings of how it looks are one choice.
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Navn", "Utseende"]);
    await userEvent.click(screen.getByRole("button", { name: "Bruk min" }));
    await saved;
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls[0]["X-Havn-Seen"]).toBe("5");
    expect(calls[1]["X-Havn-Page"]).toBe(calls[0]["X-Havn-Page"]);
  });

  it("writes nothing when the other one is kept, and Escape is that", async () => {
    const calls = server();
    render(<ClashDialog />);
    const saved = save().catch((e) => e);
    await screen.findByRole("dialog", { name: "Geir has changed this" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Keep the one from Geir" })).toHaveFocus());
    await userEvent.keyboard("{Escape}");
    expect(await saved).toBeInstanceOf(Kept);
    expect(calls).toHaveLength(1);
  });
});
