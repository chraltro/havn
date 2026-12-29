import { act, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LONG_WAIT_MS, TELL_KEY, useTellWhenReady } from "../tellWhenReady";
import type { Payload } from "../types";
import { show } from "./helpers";

const view = (pending: boolean, title = "Lager svaret") => ({ session: { id: "s" }, step: { id: title, title, pending } }) as unknown as Payload;
const said: [string, NotificationOptions][] = [];
let permission: NotificationPermission;

function Page({ now }: { now: Payload }) {
  const tell = useTellWhenReady(now);
  return tell ? (
    <p>
      <button onClick={tell.yes}>Si fra</button>
      <button onClick={tell.no}>Nei</button>
    </p>
  ) : null;
}
const away = (hidden: boolean) => Object.defineProperty(document, "hidden", { configurable: true, value: hidden });
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  localStorage.clear();
  said.length = 0;
  permission = "default";
  vi.useFakeTimers();
  vi.stubGlobal("isSecureContext", true);
  class Shown {
    static get permission() {
      return permission;
    }
    static requestPermission = async () => (permission = "granted");
    constructor(title: string, options: NotificationOptions) {
      said.push([title, options]);
    }
  }
  vi.stubGlobal("Notification", Shown);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  away(false);
});

describe("being told that it is ready", () => {
  it("is asked about once, after a long wait, and said when the page is not looked at", async () => {
    const { rerender } = show(<Page now={view(true)} />);
    await wait(LONG_WAIT_MS - 1000);
    expect(screen.queryByText("Si fra")).toBeNull();
    await wait(1000);
    screen.getByText("Si fra").click();
    await wait(0);
    expect(localStorage.getItem(TELL_KEY)).toBe("yes");
    expect(screen.queryByText("Si fra")).toBeNull();
    away(true);
    rerender(<Page now={view(false, "Ukens bestselger")} />);
    expect(said).toEqual([["Klart i havn", { body: "Ukens bestselger", tag: window.location.href }]]);
    // A short wait says nothing.
    rerender(<Page now={view(true)} />);
    await wait(5000);
    rerender(<Page now={view(false)} />);
    expect(said).toHaveLength(1);
  });

  it("takes no for an answer, and says nothing to somebody who looks", async () => {
    const { rerender } = show(<Page now={view(true)} />);
    await wait(LONG_WAIT_MS);
    act(() => screen.getByText("Nei").click());
    away(true);
    permission = "granted";
    rerender(<Page now={view(false)} />);
    expect(said).toEqual([]);
    rerender(<Page now={view(true)} />);
    await wait(LONG_WAIT_MS);
    expect(screen.queryByText("Si fra")).toBeNull();
    localStorage.setItem(TELL_KEY, "yes");
    away(false);
    rerender(<Page now={view(false)} />);
    expect(said).toEqual([]);
  });
});
