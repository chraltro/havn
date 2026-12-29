import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const getRewindRuns = vi.fn();

vi.mock("../api", () => ({
  api: {
    getDAG: () => Promise.resolve({
      nodes: [{ id: "bronze.orders", schema: "bronze", type: "table", path: "transform/bronze/orders.sql" }],
      edges: [],
    }),
    getLineage: () => Promise.resolve(null),
    getAllLineage: () => Promise.resolve(null),
    getRewindRuns: (...args) => getRewindRuns(...args),
    getRewindSnapshots: () => Promise.resolve([]),
    listModels: () => Promise.resolve([]),
  },
}));

vi.mock("../PipelineContext", () => ({
  usePipeline: () => ({ runSelection: vi.fn() }),
}));

const { default: DAGPanel } = await import("./DAGPanel");

// The API returns the newest run first.
const RUNS = [
  { run_id: "r3", status: "failed", trigger: "manual", started_at: "2026-12-11T14:02:00" },
  { run_id: "r2", status: "success", trigger: "schedule", started_at: "2026-12-11T10:00:00" },
  { run_id: "r1", status: "success", trigger: "manual", started_at: "2026-12-10T09:30:00" },
];

describe("DAGPanel rewind timeline", () => {
  beforeEach(() => {
    getRewindRuns.mockReset().mockResolvedValue(RUNS);
  });

  async function openTimeline() {
    render(<DAGPanel onOpenFile={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Rewind" }));
    return screen.findByRole("button", { name: /^Run 3 of 3/ });
  }

  it("gives each run a button that says which run it is and how it ended", async () => {
    await openTimeline();

    expect(screen.getByRole("button", { name: "Run 1 of 3, success, 2026-12-10 09:30" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run 2 of 3, success, 2026-12-11 10:00" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run 3 of 3, failed, 2026-12-11 14:02" })).toBeInTheDocument();
  });

  it("opens on the last good run before the one that went wrong", async () => {
    render(<DAGPanel onOpenFile={vi.fn()} showConfirm={vi.fn()} />);
    await screen.findByRole("button", { name: "Rewind" });
    fireEvent(window, new CustomEvent("havn-subtab", { detail: { tab: "DAG", subTab: "Rewind", filter: String(Date.parse(RUNS[0].started_at)) } }));
    const good = await screen.findByRole("button", { name: /^Run 2 of 3/ });
    await waitFor(() => expect(good.getAttribute("aria-current")).toBe("true"));
    expect(screen.getByText(/Click a model to see its table as it was after this run/)).toBeInTheDocument();
  });

  it("marks the selected run and only that run is a tab stop", async () => {
    const newest = await openTimeline();

    expect(newest.getAttribute("aria-current")).toBe("true");
    expect(newest.tabIndex).toBe(0);
    expect(screen.getByRole("button", { name: /^Run 2 of 3/ }).tabIndex).toBe(-1);
  });

  it("selects a run when its button is activated, without needing a pointer position", async () => {
    await openTimeline();

    fireEvent.click(screen.getByRole("button", { name: /^Run 1 of 3/ }));

    expect(screen.getByRole("button", { name: /^Run 1 of 3/ }).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("button", { name: /^Run 3 of 3/ }).getAttribute("aria-current")).toBeNull();
  });

  it("moves between runs with the arrow keys and keeps focus on the selected run", async () => {
    const newest = await openTimeline();
    newest.focus();

    fireEvent.keyDown(newest, { key: "ArrowLeft" });
    const middle = screen.getByRole("button", { name: /^Run 2 of 3/ });
    expect(middle.getAttribute("aria-current")).toBe("true");
    await waitFor(() => expect(document.activeElement).toBe(middle));

    fireEvent.keyDown(middle, { key: "ArrowRight" });
    expect(screen.getByRole("button", { name: /^Run 3 of 3/ }).getAttribute("aria-current")).toBe("true");

    // The ends of the timeline stop the selection.
    fireEvent.keyDown(screen.getByRole("button", { name: /^Run 3 of 3/ }), { key: "ArrowRight" });
    expect(screen.getByRole("button", { name: /^Run 3 of 3/ }).getAttribute("aria-current")).toBe("true");
  });

  it("marks a failed run with a cross as well as a colour", async () => {
    await openTimeline();

    expect(screen.getByRole("button", { name: /^Run 3 of 3, failed/ }).textContent).toBe("✗");
    expect(screen.getByRole("button", { name: /^Run 2 of 3, success/ }).textContent).toBe("");
  });
});
