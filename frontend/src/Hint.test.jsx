import React, { useEffect } from "react";
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { HintProvider, useHintTriggerFn } from "./HintSystem";
import Hint from "./Hint";

function Trigger({ name }) {
  const set = useHintTriggerFn();
  useEffect(() => { set(name, true); }, [set, name]);
  return null;
}

const show = (name, target) => render(
  <HintProvider>
    <Trigger name={name} />
    {target && <div data-havn-hint={target} data-testid="target">target</div>}
    <Hint onNavigate={() => {}} />
  </HintProvider>,
);

describe("Hint", () => {
  beforeEach(() => { localStorage.clear(); });

  it("shows a hint next to its target", () => {
    show("dagOpened", "dag-canvas");
    expect(screen.getByRole("status")).toHaveTextContent("double-click it to open its file");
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
