import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LocaleContext } from "../simple/context";
import Noted, { Remember } from "../simple/parts/Noted";
import type { Noted as Said, Notes } from "../simple/types";
import NotesPanel from "./NotesPanel";

const VAT = { id: "aaa", text: "Revenue is without VAT", by: "Kari Vik", at: "2026-12-30T09:00:00+00:00" };
const SHORT = { id: "bbb", text: "Short answers", by: "Per", at: "2026-12-30T09:00:00+00:00" };
const LISTS: Notes = { everyone: [VAT], own: [SHORT], suggested: [], can_write: true, alone: false };
const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../api", async (real) => ({ ...(await real<object>()), request: api.request }));
const sent = () => api.request.mock.calls.filter(([, o]) => o?.method).map(([path, o]) => [o.method, path.split("?")[0], o.body && JSON.parse(o.body)]);
const answers = (lists: Partial<Notes> = {}) => api.request.mockResolvedValue({ ...LISTS, ...lists });

beforeEach(() => {
  api.request.mockReset();
  answers();
});
afterEach(cleanup);
const button = (name: string | RegExp) => screen.getByRole("button", { name });

describe("the notes", () => {
  it("are two lists, and one is changed, paused, given to everyone or deleted where it stands", async () => {
    const user = userEvent.setup();
    render(<NotesPanel />);
    expect(await screen.findByText(/Kari Vik, /)).toBeInTheDocument();
    await user.click(button("Change “Short answers”"));
    const field = screen.getByRole("textbox", { name: "Note" });
    await user.clear(field);
    await user.type(field, "Tables, please");
    await user.click(button("Save"));
    expect(sent()).toEqual([["PUT", "/simple/notes/own/bbb", { text: "Tables, please" }]]);
    await user.click(button("Change “Short answers”"));
    await user.click(button("Pause"));
    await user.click(button("Change “Short answers”"));
    await user.click(button("Make it count for everyone"));
    await user.click(button("Change “Revenue is without VAT”"));
    expect(screen.queryByRole("button", { name: "Make it count for everyone" })).toBeNull();
    await user.click(button("Delete"));
    await user.click(await screen.findByRole("button", { name: "Undo" }));
    expect(sent().slice(1)).toEqual([
      ["PUT", "/simple/notes/own/bbb", { paused: true }],
      ["PUT", "/simple/notes/own/bbb", { for_everyone: true }],
      ["DELETE", "/simple/notes/everyone/aaa", undefined],
      ["POST", "/simple/notes", { whose: "everyone", text: "Revenue is without VAT" }],
    ]);
  });

  it("keeps what was written when it could not be added", async () => {
    const user = userEvent.setup();
    render(<NotesPanel />);
    await user.click((await screen.findAllByRole("button", { name: "New note" }))[1]);
    const field = screen.getByLabelText("New note");
    await user.type(field, "Short answers");
    api.request.mockRejectedValueOnce(new Error("It is there already."));
    await user.click(button("Add"));
    expect(await screen.findByRole("alert")).toHaveTextContent("It is there already.");
    expect(field).toHaveValue("Short answers");
    await user.click(button("Add"));
    await waitFor(() => expect(field).not.toBeInTheDocument());
  });

  it("lets somebody who only reads suggest one, and take the suggestion back", async () => {
    const user = userEvent.setup();
    answers({ can_write: false, suggested: [{ id: "ccc", text: "Leave out our own firm", by: "Per" }] });
    render(<NotesPanel />);
    expect(await screen.findByRole("button", { name: "Suggest a note for everyone" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change “Revenue is without VAT”" })).toBeNull();
    await user.click(button("Withdraw"));
    expect(sent()).toEqual([["DELETE", "/simple/notes/suggested/ccc", undefined]]);
  });

  it("are one list where there is one person, and open at the one an answer points to", async () => {
    answers({ alone: true, own: [] });
    render(<NotesPanel first="aaa" />);
    expect(await screen.findByRole("textbox", { name: "Note" })).toHaveValue("Revenue is without VAT");
    expect(screen.queryByRole("heading")).toBeNull();
    expect(screen.getAllByRole("button", { name: "New note" })).toHaveLength(1);
  });
});

describe("under an answer", () => {
  const said: Said = { followed: [], against: [], remember: null, can_write: true, alone: false };
  const show = (over: Partial<Said>) =>
    render(
      <LocaleContext.Provider value="en">
        <Remember noted={{ ...said, ...over }} />
        <Noted noted={{ ...said, ...over }} />
      </LocaleContext.Provider>,
    );

  it("stand the notes it follows, as links to them", () => {
    show({ followed: [VAT] });
    expect(screen.getByRole("link", { name: VAT.text })).toHaveAttribute("href", "/simple/notes?note=aaa");
  });

  it("stands an offer to remember a correction, for oneself or for everyone", async () => {
    const user = userEvent.setup();
    show({ remember: { text: "Show amounts in thousands", counts: false } });
    const field = screen.getByLabelText("Should havn remember this for next time?");
    await user.type(field, " always");
    await user.click(button("Only for me"));
    expect(sent()).toEqual([["POST", "/simple/notes", { whose: "own", text: "Show amounts in thousands always" }]]);
    expect(await screen.findByRole("status")).toHaveTextContent("havn remembers it from the next question.");
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("is not only for oneself when it changes what a number holds", () => {
    show({ remember: { text: "Revenue is without VAT", counts: true }, can_write: false });
    expect(screen.queryByRole("button", { name: "Only for me" })).toBeNull();
    expect(button("Suggest it for everyone")).toBeInTheDocument();
  });

  it("stands that a note of one's own was not followed, and a way to make it a rule", async () => {
    const user = userEvent.setup();
    const { container } = show({ against: [SHORT] });
    expect(container).toHaveTextContent("Your note “Short answers” changes what a number means");
    await user.click(within(container).getByRole("button", { name: "Make it count for everyone" }));
    expect(sent()).toEqual([["PUT", "/simple/notes/own/bbb", { for_everyone: true }]]);
  });
});
