import React, { useEffect } from "react";
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, act, fireEvent } from "@testing-library/react";
import { HintProvider, useHintSettings, useHintTriggerFn } from "./HintSystem";
import Hint from "./Hint";

function Trigger({ name }) {
  const set = useHintTriggerFn();
  useEffect(() => { set(name, true); }, [set, name]);
  return null;
}

function OnAgain() {
  const { setTips } = useHintSettings();
  return <button onClick={() => setTips(true)}>on again</button>;
}

// jsdom lays nothing out, so the target is given the size it would have on a page.
const sized = (height) => (el) => {
  if (el) el.getBoundingClientRect = () => ({ top: 100, left: 100, right: 300, bottom: 100 + height, width: 200, height });
};

const show = (name, target, height = 40) => render(
  <HintProvider>
    <Trigger name={name} />
    {target && <div ref={sized(height)} data-havn-hint={target} data-testid="target">target</div>}
    <OnAgain />
    <Hint onNavigate={() => {}} />
  </HintProvider>,
);

describe("Hint", () => {
  beforeEach(() => { localStorage.clear(); });

  it("shows a hint about something on the page", () => {
    show("dagOpened", "dag-canvas");
    expect(screen.getByRole("status")).toHaveTextContent("double-click it to open its file");
  });

  it("stands in the page and not over it", () => {
    show("dagOpened", "dag-canvas");
    expect(screen.getByRole("status").style.position).toBe("");
  });

  it("does not come while somebody works, nor go under their hand, and is not used up unseen", () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      const at = (page, name) => (
        <HintProvider>
          {name && <Trigger name={name} />}
          <div ref={sized(40)} data-havn-hint="dag-canvas" />
          <Hint page={page} onNavigate={() => {}} />
        </HintProvider>
      );
      const { rerender } = render(at("Editor"));
      fireEvent.pointerDown(document.body);
      rerender(at("Editor", "dagOpened"));
      act(() => { vi.advanceTimersByTime(60000); });
      expect(screen.queryByRole("status")).toBeNull();
      rerender(at("DAG", "dagOpened"));
      expect(screen.getByRole("status")).toBeInTheDocument();
      act(() => { vi.advanceTimersByTime(60000); });
      expect(screen.getByRole("status")).toBeInTheDocument();
      rerender(at("Tables", "dagOpened"));
      expect(screen.queryByRole("status")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("is turned off for good, and on again", () => {
    const { unmount } = show("dagOpened", "dag-canvas");
    fireEvent.click(screen.getByRole("button", { name: "Turn off tips" }));
    expect(screen.queryByRole("status")).toBeNull();
    unmount();
    show("connectorStale");
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.click(screen.getByText("on again"));
    expect(screen.getByRole("status")).toHaveTextContent("One or more connectors");
  });

  it("does not point at a target that has nothing in it", () => {
    show("dagOpened", "dag-canvas", 0);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("stays away on a phone, where it would cover the controls of the page", () => {
    vi.stubGlobal("matchMedia", (query) => ({ matches: query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {} }));
    try {
      show("dagOpened", "dag-canvas");
      expect(screen.queryByRole("status")).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("hides an explanation of something that is not on the page", () => {
    show("dagOpened");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("still shows a hint that offers an action", () => {
    show("connectorStale");
    expect(screen.getByRole("button", { name: "View connectors" })).toBeInTheDocument();
  });

  it("stops rendering once it is placed", async () => {
    show("dagOpened", "dag-canvas");
    const measure = vi.spyOn(screen.getByTestId("target"), "getBoundingClientRect");
    await act(() => new Promise((r) => setTimeout(r, 100)));
    measure.mockClear();
    await act(() => new Promise((r) => setTimeout(r, 200)));
    expect(measure).not.toHaveBeenCalled();
  });
});
