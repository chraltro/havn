import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

const getModelBuilders = vi.fn();
const releaseModel = vi.fn(() => Promise.resolve({}));
vi.mock("../api", () => ({ api: {
  getSnapshotSample: () => Promise.resolve(null),
  getModelBuilders: (...a) => getModelBuilders(...a),
  releaseModel: (...a) => releaseModel(...a),
} }));

const { DetailPanel } = await import("./DetailPanel");
const props = {
  modelName: "gold.pay", runId: "r1", runs: [], onClose: vi.fn(),
  snapshotsByRun: { r1: { "gold.pay": { file_path: "x.parquet", row_count: 1, col_count: 1, size_bytes: 10 } } },
};

describe("a table with no snapshot", () => {
  it("says that a loaded table is not kept, and what to do", () => {
    render(<DetailPanel {...props} modelName="landing.employees" />);
    expect(screen.getByText("Rewind keeps what models build. A loaded table is not kept: load it again, or restore a backup.")).toBeInTheDocument();
  });
});

describe("restoring a table", () => {
  beforeEach(() => getModelBuilders.mockReset().mockResolvedValue([{ name: "hr-nightly", next_run: "2026-12-28T14:27:00" }]));

  it("names the job that builds it next, and keeps it by itself", async () => {
    const onRestore = vi.fn(() => Promise.resolve());
    const showConfirm = vi.fn(() => Promise.resolve(true));
    render(<DetailPanel {...props} onRestore={onRestore} showConfirm={showConfirm} />);
    fireEvent.click(screen.getByRole("button", { name: "Restore to this point" }));
    await waitFor(() => expect(onRestore).toHaveBeenCalledWith("r1", "gold.pay", true));
    expect(showConfirm.mock.calls[0][1]).toMatch(/hr-nightly will skip this table, also at 2026-12-28 14:27, until you release it/);
  });

  it("says that it will be written over when it is not kept", async () => {
    const onRestore = vi.fn(() => Promise.resolve());
    const showConfirm = vi.fn(() => Promise.resolve(true));
    render(<DetailPanel {...props} onRestore={onRestore} showConfirm={showConfirm} />);
    fireEvent.click(screen.getByLabelText("Keep it like this until I release it"));
    fireEvent.click(screen.getByRole("button", { name: "Restore to this point" }));
    await waitFor(() => expect(onRestore).toHaveBeenCalledWith("r1", "gold.pay", false));
    expect(showConfirm.mock.calls[0][1]).toMatch(/hr-nightly will build it, the next time 2026-12-28 14:27, and writes over what you restore/);
  });

  it("shows who holds it, and releases it", async () => {
    const onReleased = vi.fn();
    render(<DetailPanel {...props} held={{ held_at: "2026-12-28 14:26:00", held_by: "henrik" }} onReleased={onReleased} />);
    expect(screen.getByText(/Held since 2026-12-28 14:26 by henrik/)).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Release" })); });
    expect(releaseModel).toHaveBeenCalledWith("gold.pay");
    expect(onReleased).toHaveBeenCalled();
  });
});
