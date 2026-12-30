import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, act, fireEvent } from "@testing-library/react";

const getStandingStill = vi.fn();
vi.mock("./api", () => ({ api: { getStandingStill: (...a) => getStandingStill(...a) } }));
const { default: NotScheduled } = await import("./NotScheduled");

beforeEach(() => getStandingStill.mockReset());

describe("NotScheduled", () => {
  it("names what no schedule refreshes, and a load with its script", async () => {
    getStandingStill.mockResolvedValue({
      tables: [{ name: "gold.income", script: null }, { name: "landing.x", script: "ingest/x.py" }], reads: ["gold.income"], scheduler_runs: true,
    });
    render(<NotScheduled dashboardId="d1" />);
    const note = await screen.findByRole("note");
    expect(note.textContent).toBe("2 tables here are not on a schedule.MoreHide");
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(note.textContent).toContain("landing.x, loaded by ingest/x.py");
    expect(note.textContent).toContain("Add them to a job");
  });

  it("says so when no scheduler runs, and nothing when all is well", async () => {
    getStandingStill.mockResolvedValue({ tables: [], reads: ["gold.a"], scheduler_runs: false });
    const { rerender } = render(<NotScheduled dashboardId="d1" />);
    expect((await screen.findByRole("note")).textContent).toContain("No scheduler is running");
    getStandingStill.mockResolvedValue({ tables: [], reads: ["gold.a"], scheduler_runs: true });
    rerender(<NotScheduled dashboardId="d2" />);
    await act(async () => {});
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("can be put away for these tables, and is back for others", async () => {
    const tell = (name) => getStandingStill.mockResolvedValue({ tables: [{ name, script: null }], reads: [name], scheduler_runs: true });
    tell("gold.a");
    const { unmount } = render(<NotScheduled dashboardId="d3" />);
    fireEvent.click(await screen.findByRole("button", { name: "Hide" }));
    expect(screen.queryByRole("note")).toBeNull();
    unmount();
    const again = render(<NotScheduled dashboardId="d3" />);
    await act(async () => {});
    expect(screen.queryByRole("note")).toBeNull();
    again.unmount();
    tell("gold.b");
    render(<NotScheduled dashboardId="d3" />);
    expect((await screen.findByRole("note")).textContent).toContain("gold.b");
  });
});
