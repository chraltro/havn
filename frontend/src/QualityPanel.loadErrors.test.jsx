import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const api = {
  getFreshness: vi.fn(),
  getProfiles: vi.fn(),
  getAssertions: vi.fn(),
  getContracts: vi.fn(),
  getContractHistory: vi.fn(),
  getAnomalies: vi.fn(),
  getUnitTests: () => Promise.resolve({ tests: [] }),
  getSentinelSources: () => Promise.resolve([]),
  getWatchedNumbers: () => Promise.reject(new Error("down")),
};
vi.mock("./api", () => ({ onWrite: new Set(), api: new Proxy({}, { get: (_, k) => (...a) => api[k](...a) }) }));
vi.mock("./PipelineContext", () => ({ usePipeline: () => ({ addOutput: vi.fn(), runContracts: vi.fn() }) }));

const { default: QualityPanel } = await import("./QualityPanel");

const ASSERTION = { model: "gold.orders", expression: "row_count > 0", passed: true, checked_at: "2026-10-01" };

beforeEach(() => {
  api.getFreshness.mockResolvedValue([{ model: "silver.a", last_run_at: "2026-10-01 05:00:00", hours_since_run: 2, is_stale: false, row_count: 9 }]);
  api.getProfiles.mockResolvedValue([]);
  api.getAssertions.mockResolvedValue([ASSERTION]);
  api.getContracts.mockResolvedValue([]);
  api.getContractHistory.mockResolvedValue([]);
  api.getAnomalies.mockResolvedValue([]);
});

describe("QualityPanel load errors", () => {
  it("shows a failed anomalies load as an error, not as zero anomalies", async () => {
    api.getAnomalies.mockRejectedValue(new Error("anomaly store unavailable"));
    render(<QualityPanel addOutput={vi.fn()} />);
    await screen.findByText("silver.a");

    fireEvent.click(screen.getByRole("tab", { name: "Anomalies" }));
    expect(screen.getByRole("alert").textContent).toContain("Could not load anomalies: anomaly store unavailable");
    expect(screen.queryByText(/No anomalies detected/)).toBeNull();
    // Nor does the page with every check leave it out in silence.
    fireEvent.click(screen.getByRole("tab", { name: "All checks" }));
    expect(screen.getByText(/^Unusual numbers.*: Could not be read$/)).toBeInTheDocument();
  });

  it("does not turn a failed assertions load into a pass rate", async () => {
    api.getAssertions.mockRejectedValue(new Error("boom"));
    render(<QualityPanel addOutput={vi.fn()} />);
    await screen.findByText("silver.a");

    expect(screen.getByText(/^Assertions.*: Could not be read$/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Assertions" }));
    expect(screen.getByRole("alert").textContent).toContain("Could not load assertions: boom");
    expect(screen.queryByText("No assertions defined")).toBeNull();
  });

  it("leaves the other tabs alone and recovers on Retry", async () => {
    api.getAnomalies.mockRejectedValueOnce(new Error("down"));
    render(<QualityPanel addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: "Freshness" }));
    await screen.findByText("silver.a");
    expect(screen.queryByRole("alert")).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "Anomalies" }));
    const before = api.getAnomalies.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(api.getAnomalies.mock.calls.length).toBe(before + 1);
  });
});
