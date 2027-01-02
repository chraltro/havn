import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const getHome = vi.fn();
const restoreDeploy = vi.fn();
const takeBackup = vi.fn();
const dismissAttention = vi.fn();
vi.mock("./api", () => ({ api: { takeBackup: () => takeBackup(), dismissAttention: (...a) => dismissAttention(...a), getHome: (...a) => getHome(...a), restoreDeploy: (...a) => restoreDeploy(...a) } }));

const { default: HomePanel } = await import("./HomePanel");
const { runName } = await import("./runOrigin");

const HOME = {
  project_name: "harbour",
  is_sample: false,
  has_data: true,
  tiles: {
    models: { total: 5, changed: 1, never_built: 1, up_to_date: 3 },
    checks: { passed: 10, failed: 1, warned: 1, contracts_failed: 0 },
    last_run: { pipeline_run_id: "r1", target: "full-refresh", started_at: null, status: "failed", duration_ms: 108000, model_count: 5, error_count: 1, rows: 2100 },
    warehouse: { size_bytes: 1932735283, last_backup: null },
  },
  attention: [
    { kind: "assertion", severity: "error", title: "Check failed in silver.orders", subject: "silver.orders",
      detail: "no_nulls(customer_id) · 14 nulls", at: null, path: "transform/silver/orders.sql",
      sql: 'SELECT * FROM silver.orders WHERE "customer_id" IS NULL' },
    { kind: "anomaly", severity: "warn", title: "Unusual row count in gold.revenue", subject: "gold.revenue",
      detail: "row count dropped", at: null, path: null, sql: null },
  ],
  attention_total: 2,
  runs: [
    { pipeline_run_id: "r0", target: "full-refresh", started_at: null, status: "success", duration_ms: 50000, model_count: 5, error_count: 0, rows: 10 },
    { pipeline_run_id: "r1", target: "full-refresh", started_at: null, status: "failed", duration_ms: 108000, model_count: 5, error_count: 1, rows: 10 },
  ],
  layers: [
    { schema: "silver", models: [
      { name: "orders", full_name: "silver.orders", path: "transform/silver/orders.sql", status: "failing", materialized: "table", last_run_at: null, row_count: 3 },
      { name: "dim", full_name: "silver.dim", path: "transform/silver/dim.sql", status: "fresh", materialized: "table", last_run_at: null, row_count: 3 },
    ] },
  ],
};

function renderHome(props = {}) {
  const handlers = {
    onNavigate: vi.fn(), onOpenFile: vi.fn(), onRunPipeline: vi.fn(), onQuery: vi.fn(),
    onClearSample: vi.fn(), onAttentionCount: vi.fn(),
  };
  render(<HomePanel running={false} refreshKey={0} firstRun={<div>first run</div>} {...handlers} {...props} />);
  return handlers;
}

describe("HomePanel", () => {
  beforeEach(() => { getHome.mockReset(); getHome.mockResolvedValue(HOME); });

  it("names a run by its job, its one target or its step count", () => {
    expect(runName({ name: "hr-nightly", model_count: 2, target: "hr.py" })).toBe("hr-nightly");
    expect(runName({ model_count: 1, target: "gold.orders" })).toBe("gold.orders");
    expect(runName({ model_count: 6, target: "bronze.x" })).toBe("6 steps");
  });

  it("offers to start fresh only where the server would do it", async () => {
    getHome.mockResolvedValue({ ...HOME, is_sample: true, can_start_fresh: false });
    renderHome();
    await screen.findByText(/sample earthquake project/);
    expect(screen.queryByText("Start fresh")).toBeNull();
    getHome.mockResolvedValue({ ...HOME, is_sample: true, can_start_fresh: true });
    const h = renderHome();
    fireEvent.click(await screen.findByText("Start fresh"));
    expect(h.onClearSample).toHaveBeenCalled();
  });

  it("renders tiles and reports the error count", async () => {
    const h = renderHome();
    await screen.findByText("Pipeline health");
    expect(screen.getByText("1m 48s")).toBeTruthy();
    expect(screen.getByText("1 failing")).toBeTruthy();
    expect(screen.getByText("no backup yet")).toBeTruthy();
    expect(h.onAttentionCount).toHaveBeenCalledWith(1);
  });

  it("takes a backup from the tile, and is calm about a first night to come", async () => {
    const backup = { supported: true, running: true, at: "03:30", problem: null };
    const withBackup = (last_backup) => ({ ...HOME, tiles: { ...HOME.tiles, warehouse: { size_bytes: 1024, last_backup, backup } } });
    getHome.mockResolvedValue(withBackup(null));
    takeBackup.mockResolvedValue({});
    renderHome();
    expect(await screen.findByText("first backup soon")).toBeTruthy();
    getHome.mockResolvedValue(withBackup({ timestamp: new Date().toISOString(), verified: true }));
    fireEvent.click(screen.getByRole("button", { name: "Back up now" }));
    expect(await screen.findByText("verified")).toBeTruthy();
    expect(takeBackup).toHaveBeenCalledTimes(1);
  });

  it("offers the next action on each attention item", async () => {
    const h = renderHome();
    await screen.findByText("Check failed in silver.orders");
    fireEvent.click(screen.getByText("See rows"));
    expect(h.onQuery).toHaveBeenCalledWith(HOME.attention[0].sql);
    fireEvent.click(screen.getByText("Open"));
    expect(h.onOpenFile).toHaveBeenCalledWith("transform/silver/orders.sql");
    fireEvent.click(screen.getByText("Quality"));
    expect(h.onNavigate).toHaveBeenCalledWith("Quality");
  });

  it("opens a failed build at the line it named", async () => {
    const BUILD = {
      kind: "build", severity: "error", title: "Build failed: silver.overdue", subject: "silver.overdue",
      detail: "pre-build validation (line 26): Column 'due_dat' not found", at: null,
      path: "transform/silver/overdue.sql", line: 26, sql: null,
    };
    getHome.mockResolvedValueOnce({ ...HOME, attention: [BUILD], attention_total: 1 });
    const h = renderHome();
    await screen.findByText("Build failed: silver.overdue");
    fireEvent.click(screen.getByText("Open"));
    expect(h.onOpenFile).toHaveBeenCalledWith("transform/silver/overdue.sql", 26);
  });

  it("opens a model from its layer chip", async () => {
    const h = renderHome();
    await screen.findByText("Pipeline health");
    fireEvent.click(screen.getByTitle(/silver\.orders · failing/));
    expect(h.onOpenFile).toHaveBeenCalledWith("transform/silver/orders.sql");
  });

  it("restores an interrupted deploy after confirming", async () => {
    const DEPLOY = {
      kind: "deploy", severity: "error", title: "Deploy of main to prod was interrupted", subject: "prod",
      detail: "3 model(s) may be half deployed.", at: null, path: null, sql: null, deploy_id: "deploy-1",
    };
    getHome.mockResolvedValueOnce({ ...HOME, attention: [DEPLOY], attention_total: 1 });
    restoreDeploy.mockResolvedValue({ status: "rolled_back" });
    const showConfirm = vi.fn().mockResolvedValue(true);
    renderHome({ showConfirm });

    fireEvent.click(await screen.findByRole("button", { name: "Restore" }));
    await waitFor(() => expect(restoreDeploy).toHaveBeenCalledWith("deploy-1"));
    expect(showConfirm.mock.calls[0][0]).toBe("Restore prod?");
    await waitFor(() => expect(getHome).toHaveBeenCalledTimes(2)); // reloaded afterwards
  });

  it("does nothing when the restore is not confirmed, and shows a failed one", async () => {
    const DEPLOY = {
      kind: "deploy", severity: "error", title: "Deploy of main to prod was interrupted", subject: "prod",
      detail: "", at: null, path: null, sql: null, deploy_id: "deploy-1",
    };
    getHome.mockResolvedValue({ ...HOME, attention: [DEPLOY], attention_total: 1 });
    restoreDeploy.mockReset();
    const showConfirm = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    renderHome({ showConfirm });

    fireEvent.click(await screen.findByRole("button", { name: "Restore" }));
    await waitFor(() => expect(showConfirm).toHaveBeenCalledTimes(1));
    expect(restoreDeploy).not.toHaveBeenCalled();

    restoreDeploy.mockRejectedValue(new Error("Another deploy is running"));
    fireEvent.click(screen.getByRole("button", { name: "Restore" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Restore failed: Another deploy is running");
  });

  it("says so when nothing needs attention", async () => {
    getHome.mockResolvedValue({ ...HOME, attention: [], attention_total: 0 });
    renderHome();
    expect(await screen.findByText("Nothing needs attention")).toBeTruthy();
  });

  it("shows the first-run panel before there is any data", async () => {
    getHome.mockResolvedValue({ ...HOME, has_data: false });
    renderHome();
    expect(await screen.findByText("first run")).toBeTruthy();
  });

  it("offers a retry when loading fails", async () => {
    getHome.mockRejectedValueOnce(new Error("boom"));
    renderHome();
    fireEvent.click(await screen.findByText("Retry"));
    await waitFor(() => expect(getHome).toHaveBeenCalledTimes(2));
  });

  it("puts an entry away until it happens again, and brings it back", async () => {
    const failed = { kind: "build", severity: "error", title: "Ingest failed: pay.py", subject: "pay.py", detail: "no", at: "2026-12-28T14:34:57.275+01:00", path: "ingest/pay.py", sql: null, key: "k1" };
    getHome.mockResolvedValue({ ...HOME, attention: [failed] });
    dismissAttention.mockReset()
      .mockResolvedValueOnce({ ...HOME, attention: [], dismissed: [{ ...failed, dismissed_by: "kari" }] })
      .mockResolvedValueOnce({ ...HOME, attention: [failed], dismissed: [] });
    const h = renderHome();
    fireEvent.click(await screen.findByRole("button", { name: "Rewind" }));
    expect(h.onNavigate).toHaveBeenLastCalledWith(`DAG:Rewind:${Date.parse(failed.at)}`);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss: Ingest failed: pay.py" }));
    fireEvent.click(await screen.findByRole("button", { name: "Show 1 dismissed" }));
    expect(dismissAttention).toHaveBeenLastCalledWith("k1", true);
    expect(h.onAttentionCount).toHaveBeenLastCalledWith(0);
    expect(screen.getByText(/dismissed by kari/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Bring back: Ingest failed: pay.py" }));
    expect(await screen.findByRole("button", { name: "Dismiss: Ingest failed: pay.py" })).toBeInTheDocument();
    expect(dismissAttention).toHaveBeenLastCalledWith("k1", false);
  });

  it("shows a saved answer the simple view warns about, with the way to it", async () => {
    getHome.mockResolvedValue({ ...HOME, attention: [{ kind: "answer", severity: "warn", title: "Answer: Freight per order", subject: "freight-per-order",
      detail: "Every source is checked: not checked against Tripletex", at: null, path: null, sql: null, key: "k2" }] });
    renderHome();
    expect(await screen.findByText(/not checked against Tripletex/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the answer" }).getAttribute("href")).toBe("/simple/a/freight-per-order");
  });

  it("says before the press what will run and whether anything is sent out", async () => {
    getHome.mockResolvedValue({ ...HOME, tiles: { ...HOME.tiles, last_run: null }, steps: { ingest: 2, transform: 14, export: 1 } });
    renderHome();
    expect(await screen.findByRole("button", { name: /Run and export/ })).toBeInTheDocument();
    expect(screen.getByText("Loads 2 sources, builds 14 models and runs 1 export. The exports send data out.")).toBeInTheDocument();
  });

  it("says what the table holds when a check has stopped its build", async () => {
    const failed = { kind: "assertion", severity: "error", title: "Check failed in silver.a", subject: "silver.a", detail: "no_nulls(id)", at: null, path: null, sql: null, key: "k3" };
    getHome.mockResolvedValue({ ...HOME, attention: [{ ...failed, earlier_rows: true }, { ...failed, title: "Check failed in silver.b", earlier_rows: false }] });
    renderHome();
    expect(await screen.findByText(/The table still has the rows from the last build that passed\./)).toBeInTheDocument();
    expect(screen.getByText(/There is no table until a build passes\./)).toBeInTheDocument();
  });

  it("explains the colours that are there, and only those", async () => {
    renderHome();
    const legend = await screen.findByRole("list", { name: "What the colours mean" });
    expect(legend.textContent).toBe("failing: the last build or a check failedfresh: built from the file as it is now");
  });

  it("looks again once a minute, so that what a job put right goes away", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      renderHome();
      await screen.findByText("Check failed in silver.orders");
      getHome.mockResolvedValue({ ...HOME, attention: [] });
      vi.advanceTimersByTime(61_000);
      expect(await screen.findByText("Nothing needs attention")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
