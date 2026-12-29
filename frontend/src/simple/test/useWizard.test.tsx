import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { BACKOFF_MS, FIRST_POLL_MS, seedSession, TELL_EVERY_MS, useWizard } from "../useWizard";
import { UNDO_MS } from "../later";
import type { Payload } from "../types";
import { payload, serve } from "./helpers";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const tick = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));

/** The fixtures of one flow share a session id; revisions rise as the server's do. */
const choose = payload("choose_source");
const pending = payload("loading_pending");
const mid = payload("loading_mid");
const review = payload("column_review");
const id = choose.session.id;

function open(at: Payload) {
  seedSession(at);
  return renderHook(() => useWizard(id));
}

describe("useWizard", () => {
  it("loads the session, so a reload resumes where it was", async () => {
    const calls = serve(() => ({ body: review }));
    seedSession(payload("goal"));
    const { result } = renderHook(() => useWizard(id));
    expect(result.current.view).toBeNull();
    await tick();
    expect(result.current.view?.step.component).toBe("column_review");
    expect(calls.map((c) => c.at)).toEqual([`GET /wizard/sessions/${id}`]);
  });

  it("polls while a step is pending and stops when it is not", async () => {
    const answers = [mid, review];
    const calls = serve(() => ({ body: answers.shift() ?? review }));
    const { result } = open(pending);
    await tick(FIRST_POLL_MS);
    expect(result.current.view?.step.props.tasks[0].status).toBe("done");
    await tick(mid.step.poll_ms);
    expect(result.current.view?.step.component).toBe("column_review");
    const polls = calls.length;
    await tick(60_000);
    expect(calls.length).toBe(polls);
    expect(polls).toBe(2);
  });

  it("replaces the step on a 409, without an error", async () => {
    serve(() => ({ status: 409, body: review }));
    const { result } = open(choose);
    act(() => result.current.send("continue", { selected: ["demo_accounting"] }));
    await tick();
    expect(result.current.view?.step.id).toBe(review.step.id);
    expect(result.current).toMatchObject({ fieldErrors: {}, offline: false, sending: false });
  });

  it("sends one answer for a double press", async () => {
    let reply = (_: { body: Payload }) => {};
    const calls = serve(() => new Promise((resolve) => (reply = resolve)));
    const { result } = open(choose);
    act(() => {
      result.current.send("continue", { selected: ["demo_accounting"] });
      result.current.send("continue", { selected: ["demo_accounting"] });
    });
    expect(result.current.sending).toBe(true);
    await tick();
    reply({ body: review });
    await tick();
    expect(calls).toEqual([
      {
        at: `POST /wizard/sessions/${id}/answer`,
        body: { step_id: choose.step.id, action: "continue", values: { selected: ["demo_accounting"] }, text: null },
      },
    ]);
    expect(result.current.sending).toBe(false);
  });

  it("keeps the step and shows each field's message on a 400", async () => {
    serve(() => ({ status: 400, body: { field_errors: { token: "Fyll ut dette feltet." } } }));
    const { result } = open(choose);
    act(() => result.current.send("test"));
    await tick();
    expect(result.current.view?.step.id).toBe(choose.step.id);
    expect(result.current.fieldErrors).toEqual({ token: "Fyll ut dette feltet." });
  });

  it("shows a refusal in the server's words", async () => {
    serve(() => ({ status: 403, body: { detail: "Bare en administrator kan koble til datakilder." } }));
    const { result } = open(choose);
    act(() => result.current.send("continue"));
    await tick();
    expect(result.current.refused).toBe("Bare en administrator kan koble til datakilder.");
    serve(() => ({ body: review }));
    act(() => result.current.send("continue"));
    await tick();
    expect(result.current.refused).toBeNull();
  });

  it("keeps the screen when the network fails, and sends the same answer again on retry", async () => {
    let down = true;
    const calls = serve(() => (down ? new TypeError("Failed to fetch") : { body: review }));
    const { result } = open(choose);
    act(() => result.current.send("continue", {}, "Fiken"));
    await tick();
    expect(result.current).toMatchObject({ offline: true, sending: false });
    expect(result.current.view?.step.id).toBe(choose.step.id);
    down = false;
    act(() => result.current.retry());
    await tick();
    expect(calls.map((c) => c.body.text)).toEqual(["Fiken", "Fiken"]);
    expect(result.current.offline).toBe(false);
    expect(result.current.view?.step.id).toBe(review.step.id);
  });

  it("sends what the form holds by then when it is sent again", async () => {
    let down = true;
    let typed = "Fiken";
    const calls = serve(() => (down ? new TypeError("Failed to fetch") : { body: review }));
    const { result } = open(choose);
    act(() => result.current.send("continue", () => ({ text: typed })));
    await tick();
    down = false;
    typed = "Tripletex";
    act(() => result.current.retry());
    await tick();
    expect(calls.map((c) => c.body.text)).toEqual(["Fiken", "Tripletex"]);
  });

  it("loads the session when it is opened a second time", async () => {
    const calls = serve(() => ({ body: review }));
    open(choose).unmount();
    const { result } = renderHook(() => useWizard(id));
    await tick();
    expect(calls.map((c) => c.at)).toEqual([`GET /wizard/sessions/${id}`]);
    expect(result.current.view?.step.id).toBe(review.step.id);
  });

  it("waits 2 s, then 5 s, between polls that fail", async () => {
    const calls = serve(() => new TypeError("Failed to fetch"));
    const { result } = open(pending);
    await tick(FIRST_POLL_MS);
    expect(calls.length).toBe(1);
    expect(result.current.offline).toBe(true);
    await tick(BACKOFF_MS[0]);
    expect(calls.length).toBe(2);
    await tick(BACKOFF_MS[1] - 1);
    expect(calls.length).toBe(2);
    await tick(1);
    expect(calls.length).toBe(3);
    expect(BACKOFF_MS).toEqual([2000, 5000]);
  });

  it("gets out without the network, and tells the server when it is back", async () => {
    let down = true;
    const calls = serve(() => (down ? new TypeError("Failed to fetch") : { body: review }));
    const { result } = open(pending);
    await tick(FIRST_POLL_MS);
    expect(result.current).toMatchObject({ offline: true, left: false });
    act(() => result.current.cancel());
    expect(result.current).toMatchObject({ left: true, sending: false });
    await tick(TELL_EVERY_MS);
    down = false;
    calls.length = 0;
    await tick(TELL_EVERY_MS);
    expect(calls.map((c) => c.at)).toContain(`POST /wizard/sessions/${id}/cancel`);
    calls.length = 0;
    await tick(TELL_EVERY_MS * 3);
    expect(calls.filter((c) => c.at.endsWith("/cancel"))).toEqual([]);
  });

  it("lets a question that was cancelled be taken back, and stops it when the page is left", async () => {
    const question: Payload = { ...pending, session: { ...pending.session, kind: "new_question" } };
    const calls = serve(() => ({ body: question }));
    const stopped = () => calls.filter((c) => c.at.endsWith("/cancel")).length;
    const { result, unmount } = open(question);
    act(() => result.current.cancel());
    expect(result.current.undo).not.toBeNull();
    act(() => result.current.undo!());
    expect(result.current.undo).toBeNull();
    await tick(UNDO_MS * 2);
    expect(stopped()).toBe(0);
    act(() => result.current.cancel());
    unmount();
    expect(stopped()).toBe(1);
  });

  it("gets out of a network that never answers", async () => {
    vi.stubGlobal("fetch", (_: string, init: RequestInit) =>
      new Promise((_ok, no) => init.signal?.addEventListener("abort", () => no(new DOMException("", "AbortError")))));
    const { result } = open(pending);
    act(() => result.current.cancel());
    await tick(6_000);
    expect(result.current.left).toBe(true);
  });

  it("asks at once when the network is back", async () => {
    let down = true;
    serve(() => (down ? new TypeError("Failed to fetch") : { body: review }));
    const { result } = open(pending);
    await tick(FIRST_POLL_MS);
    down = false;
    act(() => void window.dispatchEvent(new Event("online")));
    await tick();
    expect(result.current.offline).toBe(false);
    expect(result.current.view?.step.id).toBe(review.step.id);
  });

  it("does not let a late poll bring back an older step", async () => {
    let reply = (_: { body: Payload }) => {};
    serve((at) => (at.startsWith("GET") ? new Promise((r) => (reply = r)) : { body: review }));
    const { result } = open(mid);
    await tick(FIRST_POLL_MS);
    act(() => result.current.cancel());
    await tick();
    reply({ body: pending });
    await tick();
    expect(result.current.view?.step.id).toBe(review.step.id);
  });

  it("says so when the session is gone", async () => {
    serve(() => ({ status: 404, body: { detail: "Not found" } }));
    seedSession(payload("goal"));
    const { result } = renderHook(() => useWizard(id));
    await tick();
    expect(result.current.gone).toBe(true);
  });
});
