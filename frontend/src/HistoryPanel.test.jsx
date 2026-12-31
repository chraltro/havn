import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

const getPipelineRuns = vi.fn();
const getHistory = vi.fn();
const getPipelineRunDetail = vi.fn();
const getRunning = vi.fn();
const stopRunning = vi.fn();

vi.mock("./api", () => ({
  api: {
    getPipelineRuns: (...args) => getPipelineRuns(...args),
    getHistory: (...args) => getHistory(...args),
    getPipelineRunDetail: (...args) => getPipelineRunDetail(...args),
    getRunComparison: () => Promise.resolve(null),
    getRunning: (...args) => getRunning(...args),
    stopRunning: (...args) => stopRunning(...args),
  },
}));

const { default: HistoryPanel } = await import("./HistoryPanel");

const RUN = {
  pipeline_run_id: "p1", run_type: "transform", target: "silver.orders", targets: ["silver.orders"],
  model_count: 2, total_duration_ms: 1200, status: "error", error_count: 1, started_at: null,
};

beforeEach(() => {
  for (const fn of [getPipelineRuns, getHistory, getPipelineRunDetail, getRunning, stopRunning]) fn.mockReset();
  getRunning.mockResolvedValue([]);
  getPipelineRuns.mockResolvedValue([RUN]);
  getHistory.mockResolvedValue([
    { run_id: "a", run_type: "transform", target: "silver.orders", status: "error", error: "Binder Error: column x not found", started_at: null },
  ]);
});

describe("HistoryPanel view mode", () => {
  it("keeps the view the user chose when a pipeline run refreshes the list", async () => {
    render(<HistoryPanel onOpenFile={vi.fn()} />);
    await screen.findByRole("button", { name: /silver\.orders/ });

    fireEvent.click(screen.getByRole("button", { name: "All entries" }));
    expect(await screen.findByText(/Binder Error: column x not found/)).toBeInTheDocument();
    const before = getPipelineRuns.mock.calls.length;
    act(() => { window.dispatchEvent(new Event("havn-data-changed")); });
    await waitFor(() => expect(getPipelineRuns.mock.calls.length).toBeGreaterThan(before));
    await act(async () => {});

    expect(screen.getByText(/Binder Error: column x not found/)).toBeInTheDocument();
  });
});

describe("HistoryPanel", () => {
  it("says which job a run was, who started it, when, and when it was planned", async () => {
    getPipelineRuns.mockResolvedValue([
      { ...RUN, name: "hr-nightly", trigger: "scheduled", started_by: null, planned_for: "2026-03-02T06:00:00", started_at: "2026-03-02T06:00:22" },
      { ...RUN, pipeline_run_id: "p2", run_type: "ingest", target: "hr.py", model_count: 1, trigger: "manual", started_by: "henrik", started_at: "2026-03-02T14:04:09" },
    ]);
    render(<HistoryPanel onOpenFile={vi.fn()} />);
    const job = await screen.findByRole("button", { name: /hr-nightly/ });
    for (const said of ["Schedule", "2026-03-02 06:00:22", "planned 06:00, 22 s late", "2 steps"]) expect(job.textContent).toContain(said);
    const load = screen.getByRole("button", { name: /hr\.py/ });
    for (const said of ["By hand, henrik", "2026-03-02 14:04:09", "1 step"]) expect(load.textContent).toContain(said);
    fireEvent.change(screen.getByLabelText("Search job, target or person"), { target: { value: "henrik" } });
    expect(screen.queryByRole("button", { name: /hr-nightly/ })).toBeNull();
  });

  it("lists what runs now with a clock and who started it, and stops it", async () => {
    getRunning.mockResolvedValue([
      { id: "r1", kind: "run", label: "job 'night'", trigger: "manual", started_by: "eli", planned_for: null, seconds: 92, can_stop: true, stopping: false },
      { id: "q1", kind: "query", label: "sql", trigger: "manual", started_by: "vera", planned_for: null, seconds: 3, can_stop: false, stopping: false },
    ]);
    stopRunning.mockResolvedValue({ status: "stopping" });
    render(<HistoryPanel onOpenFile={vi.fn()} />);
    const now = await screen.findByRole("region", { name: "Running now" });
    expect(now.textContent).toContain("1:32");
    expect(now.textContent).toContain("By hand, eli");
    expect(now.textContent).toContain("vera");
    fireEvent.click(screen.getByRole("button", { name: "Stop job 'night'" }));
    expect(stopRunning).toHaveBeenCalledWith("r1");
    expect(screen.queryByRole("button", { name: "Stop sql" })).toBeNull();
  });

  it("expands a run from the keyboard and says why its detail did not load", async () => {
    getPipelineRunDetail.mockRejectedValue(new Error("database is locked"));
    render(<HistoryPanel onOpenFile={vi.fn()} />);

    const row = await screen.findByRole("button", { name: /silver\.orders/ });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    fireEvent.keyDown(row, { key: "Enter" });
    expect(row.getAttribute("aria-expanded")).toBe("true");

    expect((await screen.findByRole("alert")).textContent).toContain("database is locked");
    expect(screen.queryByText("Loading...")).toBeNull();
  });

  it("says of each model of a run why it was built or left as it was", async () => {
    getPipelineRunDetail.mockResolvedValue([
      { run_id: "1", target: "silver.orders", status: "success", rows_affected: 3, reason: "landing.orders changed" },
      { run_id: "2", target: "gold.sales", status: "skipped", reason: "New data was loaded, with the same rows as before" },
    ]);
    render(<HistoryPanel onOpenFile={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: /silver\.orders/ }));
    expect(await screen.findByText("landing.orders changed")).toBeTruthy();
    expect(screen.getByText("New data was loaded, with the same rows as before")).toBeTruthy();
  });

  it("sorts the grouped view from buttons, with a header cell for every row cell", async () => {
    render(<HistoryPanel onOpenFile={vi.fn()} />);
    const sortBySteps = await screen.findByRole("button", { name: "Sort by Steps" });
    fireEvent.click(sortBySteps);
    expect(screen.getByRole("button", { name: "Sort by Steps, ascending" })).toBe(sortBySteps);

    // The rows have an error-count cell before Time; the header needs the same
    // so the labels line up with their columns.
    const header = sortBySteps.parentElement;
    const row = screen.getByRole("button", { name: /silver\.orders/ });
    // The row also starts with the expand arrow, which the header's left padding stands in for.
    expect(header.children.length).toBe(row.children.length - 1);
  });

  it("sorts the flat view from header buttons and shows a long error in full on hover", async () => {
    getPipelineRuns.mockResolvedValue([]);
    render(<HistoryPanel onOpenFile={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "All entries" }));

    const status = screen.getByRole("button", { name: "Status" });
    fireEvent.click(status);
    expect(status.closest("th").getAttribute("aria-sort")).toBe("ascending");
    expect(screen.getByTitle("Binder Error: column x not found")).toBeTruthy();
  });

  it("goes from a failed run to the tables as they were before it", async () => {
    getPipelineRuns.mockResolvedValue([{ ...RUN, started_at: "2026-03-02T06:00:22Z" }]);
    getPipelineRunDetail.mockResolvedValue([]);
    const onNavigate = vi.fn();
    render(<HistoryPanel onOpenFile={vi.fn()} onNavigate={onNavigate} />);
    fireEvent.click(await screen.findByRole("button", { name: /silver\.orders/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Go back to before this run" }));
    expect(onNavigate).toHaveBeenCalledWith(`DAG:Rewind:${Date.parse("2026-03-02T06:00:22Z")}`);
  });
});
