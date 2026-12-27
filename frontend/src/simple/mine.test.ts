import { beforeEach, describe, expect, it } from "vitest";
import { isMine, markMine } from "./mine";
import { toClear } from "./pages/useStart";
import type { Home } from "./types";

const session = (id: string, kind: string, state: string) => ({ id, kind, state }) as Home["open_sessions"][number];

describe("the sessions a tab clears away when it starts something", () => {
  beforeEach(() => sessionStorage.clear());

  it("remembers the sessions this tab started, across a reload", () => {
    expect(isMine("ws_aaaaaaaaaaaa")).toBe(false);
    markMine("ws_aaaaaaaaaaaa");
    expect(isMine("ws_aaaaaaaaaaaa")).toBe(true);
    expect(JSON.parse(sessionStorage.getItem("havn.simple.sessions") || "[]")).toEqual(["ws_aaaaaaaaaaaa"]);
  });

  it("drops its own at once and leaves another tab's to the server's idle rule", () => {
    const open = [
      session("ws_mine", "new_question", "goal"),
      session("ws_other", "new_source", "choose_source"),
      session("ws_far", "new_question", "confirm"),
    ];
    expect(toClear(open, (id) => id === "ws_mine")).toEqual([
      { id: "ws_mine", idle: false },
      { id: "ws_other", idle: true },
    ]);
  });
});
