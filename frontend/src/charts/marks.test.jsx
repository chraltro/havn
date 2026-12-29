import { describe, it, expect, vi, afterEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act } from "@testing-library/react";

import { Marked, MarkContext } from "./marks";
import Bars from "./Bars";

const ROWS = [["Al", 5], ["Bo", 3]];
const bars = (actions, onPick) =>
  render(
    <MarkContext.Provider value={actions}>
      <Marked column="name"><Bars locale="en" rows={ROWS} name={(v) => String(v)} caption="Names" onPick={onPick} /></Marked>
    </MarkContext.Provider>,
  );
const first = () => screen.getAllByRole("button")[0];

afterEach(() => vi.useRealTimers());

describe("what can be done with a mark", () => {
  const offered = vi.fn();
  const actions = (column, value, name) => [{ label: `Rows of ${name}`, run: () => offered(column, value) }];

  it("comes up with the other button of the mouse, with the menu key and with Shift and F10", () => {
    for (const ask of [(el) => fireEvent.contextMenu(el), (el) => fireEvent.keyDown(el, { key: "ContextMenu" }), (el) => fireEvent.keyDown(el, { key: "F10", shiftKey: true })]) {
      const { unmount } = bars(actions, vi.fn());
      ask(first());
      fireEvent.click(screen.getByRole("button", { name: "Rows of Al" }));
      expect(offered).toHaveBeenLastCalledWith("name", "Al");
      unmount();
    }
  });

  it("comes up when a finger is held on it, and letting go does not press it as well", () => {
    vi.useFakeTimers();
    const onPick = vi.fn();
    bars(actions, onPick);
    fireEvent.pointerDown(first(), { pointerType: "touch", clientX: 5, clientY: 5 });
    act(() => vi.advanceTimersByTime(600));
    fireEvent.pointerUp(first(), { pointerType: "touch" });
    fireEvent.click(first());
    expect(screen.getByRole("button", { name: "Rows of Al" })).toBeInTheDocument();
    expect(onPick).not.toHaveBeenCalled();
  });

  it("does not come up when the finger moves the page", () => {
    vi.useFakeTimers();
    bars(actions, vi.fn());
    fireEvent.pointerDown(first(), { pointerType: "touch", clientX: 5, clientY: 5 });
    fireEvent.pointerMove(first(), { pointerType: "touch", clientX: 5, clientY: 60 });
    act(() => vi.advanceTimersByTime(600));
    expect(screen.queryByRole("button", { name: "Rows of Al" })).toBeNull();
  });

  it("is nothing on a page that offers nothing, such as a shared one", () => {
    bars(null, undefined);
    expect(screen.queryByRole("button", { name: /Rows of/ })).toBeNull();
  });
});
