import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WhyPanel, { asText } from "./WhyPanel";

const ENTRIES = [
  { at: "2027-01-02T18:00:00+00:00", kind: "asked" as const, what: "pressed continue on goal", text: "holiday pay per month" },
  { at: "2027-01-02T18:00:20+00:00", kind: "thought" as const, what: "about build_plan", why: "opus, 20 s", text: "It wants one row per month." },
  { at: "2027-01-02T18:00:30+00:00", kind: "failed" as const, what: "building stopped" },
];
const answers: Record<string, unknown> = {};
const sent: [string, RequestInit | undefined][] = [];

vi.mock("../api", () => ({
  request: (path: string, options?: RequestInit) => {
    sent.push([path, options]);
    return path in answers ? Promise.resolve(answers[path]) : Promise.reject(new Error("no such thing"));
  },
}));

beforeEach(() => {
  sent.length = 0;
  answers["/why"] = { days: 30, in_server_log: false, threads: [{ id: "ws_1", about: "new_question", user: "kari", asked: "holiday pay per month", last: ENTRIES[2].at, entries: 3, failed: 1 }] };
  answers["/why/ws_1"] = { id: "ws_1", entries: ENTRIES };
  answers["/why/server-log"] = { in_server_log: true };
});
afterEach(cleanup);

it("opens one of them, with the thinking folded under its line", async () => {
  render(<WhyPanel />);
  fireEvent.click(await screen.findByRole("button", { name: /holiday pay per month/ }));
  expect(await screen.findByText("Read the thinking")).toBeTruthy();
  expect(screen.getByText("It wants one row per month.").closest("details")?.open).toBe(false);
  expect(screen.getByText("building stopped")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Back to the list" }));
  expect(await screen.findByText("1 thing failed")).toBeTruthy();
});

it("sends the texts to the server's log only when that is ticked", async () => {
  render(<WhyPanel />);
  const box = await screen.findByRole("checkbox");
  expect((box as HTMLInputElement).checked).toBe(false);
  fireEvent.click(box);
  await vi.waitFor(() => expect((box as HTMLInputElement).checked).toBe(true));
  expect(sent.find(([path]) => path === "/why/server-log")?.[1]?.body).toBe('{"on":true}');
});

it("says so when nothing is there, and when it cannot be read", async () => {
  answers["/why"] = { days: 30, in_server_log: false, threads: [] };
  const { unmount } = render(<WhyPanel />);
  expect(await screen.findByText(/Nothing yet/)).toBeTruthy();
  unmount();
  delete answers["/why"];
  render(<WhyPanel />);
  expect((await screen.findByRole("alert")).textContent).toContain("no such thing");
});

it("gives all of it as text", () => {
  expect(asText(ENTRIES)).toContain("thought: about build_plan (opus, 20 s)\nIt wants one row per month.");
});
