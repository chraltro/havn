import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";

const getAskStatus = vi.fn();
const ask = vi.fn();
const acceptSuggestedMetric = vi.fn();
const applyChangeSet = vi.fn();
const getAskConversations = vi.fn();
const runQuery = vi.fn();
const clearAskConversations = vi.fn(() => Promise.resolve({}));

vi.mock("./api", () => ({
  api: {
    getAskStatus: (...a) => getAskStatus(...a),
    ask: (...a) => ask(...a),
    getAskConversations: (...a) => getAskConversations(...a),
    runQuery: (...a) => runQuery(...a),
    clearAskConversations: (...a) => clearAskConversations(...a),
    acceptSuggestedMetric: (...a) => acceptSuggestedMetric(...a),
    applyChangeSet: (...a) => applyChangeSet(...a),
    verifyChangeSet: vi.fn(),
    discardChangeSet: vi.fn(),
  },
}));

vi.mock("./simple/entry", () => ({ simpleConfig: () => Promise.resolve({ enabled: true }), rememberView: vi.fn(), simpleDashboardPath: (id) => id }));

// ChartPanel measures the DOM; the panel's own logic is what is under test.
vi.mock("./ChartPanel", () => ({ default: ({ forcedType }) => <div data-testid="chart">{forcedType}</div> }));

const { default: AskPanel, pivotForChart } = await import("./AskPanel");
const { startOver } = await import("./askStore");
const { default: ChangeSetCard } = await import("./ChangeSetCard");

const ANSWER = {
  status: "answered",
  question: "revenue by region",
  explanation: "Revenue per region",
  spec: { metrics: ["revenue"], dimensions: ["region"], filters: [] },
  sql: "SELECT region, SUM(amount) AS revenue FROM gold.orders GROUP BY 1",
  result: { columns: ["region", "revenue"], column_types: ["VARCHAR", "DOUBLE"], rows: [["north", 150], ["south", 30]], truncated: false },
  chart: { type: "bar", x: "region", y: ["revenue"], series: null },
  metrics: [{ name: "revenue", measure: "SUM(amount)", model: "gold.orders", filters: [], source_path: "sales.yml" }],
  lineage: [{ root: "gold.orders", nodes: [{ name: "gold.orders" }, { name: "landing.orders" }], sources: ["landing.orders"] }],
  freshness: [{ model: "gold.orders", last_run_at: "2026-10-09 10:00", hours_since_run: 1, is_stale: true }],
  warnings: ["gold.orders is stale"],
};

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  startOver();
  getAskConversations.mockResolvedValue({ conversations: [], days: 14 });
  getAskStatus.mockResolvedValue({ configured: true, metrics: 3, provider: "openai", model: "qwen", is_local: true });
});

describe("AskPanel", () => {
  it("reports an unreachable server as a failed status, not as a missing ai: section", async () => {
    getAskStatus.mockRejectedValueOnce(new Error("Failed to fetch"));
    render(<AskPanel />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load Ask status: Failed to fetch");
    expect(screen.queryByText(/Ask is not configured/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/on this machine/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says what is asked here, in the simple view and in Ship", async () => {
    render(<AskPanel />);
    expect(await screen.findByText(/from the 3 metrics/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "simple view" })).toHaveAttribute("href", "/simple");
    expect(screen.getByText(/use AI review in Ship/)).toBeInTheDocument();
  });

  it("still says how to configure Ask when the server reports it as not configured", async () => {
    getAskStatus.mockResolvedValueOnce({ configured: false, error: "No ai: section." });
    render(<AskPanel />);

    expect(await screen.findByText(/Ask is not configured: No ai: section\./)).toBeInTheDocument();
  });
  it("shows the answer with chart, spec and provenance, and sends history on follow-ups", async () => {
    ask.mockResolvedValueOnce(ANSWER).mockResolvedValueOnce({ ...ANSWER, spec: { ...ANSWER.spec, grain: "month" } });
    render(<AskPanel />);
    await screen.findByText(/on this machine/);
    const input = screen.getByLabelText("Question");
    fireEvent.change(input, { target: { value: "revenue by region" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText("Verified")).toBeInTheDocument();
    expect(screen.getByTestId("chart").textContent).toBe("bar");
    expect(screen.getByText(/gold.orders is stale/)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/How this was answered/));
    expect(screen.getByText(ANSWER.sql)).toBeInTheDocument();
    expect(screen.getByText(/gold.orders ← landing.orders/)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "now by month" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(ask).toHaveBeenCalledTimes(2));
    expect(ask.mock.calls[1][1]).toEqual([{ question: "revenue by region", spec: ANSWER.spec }]);
  });

  it("explains an unanswerable question and can save the suggested metric", async () => {
    ask.mockResolvedValue({
      status: "unanswerable", question: "avg order", explanation: "No metric measures averages.",
      closest_metrics: [{ name: "revenue", description: "" }],
      suggested_metric: { yaml: "metrics:\n- name: aov\n", path: "metrics/aov.yml", definition: { name: "aov" }, errors: [] },
      warnings: [],
    });
    acceptSuggestedMetric.mockResolvedValue({ path: "metrics/aov.yml" });
    render(<AskPanel />);
    await screen.findByText(/on this machine/);
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "avg order" } });
    fireEvent.click(screen.getByText("Ask"));
    expect(await screen.findByText(/No defined metric answers this/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Add to metrics/"));
    expect(await screen.findByText(/Saved metrics\/aov.yml/)).toBeInTheDocument();
    expect(acceptSuggestedMetric).toHaveBeenCalledWith({ name: "aov" }, "metrics/aov.yml");
  });

  it("has the conversation, an answer that came meanwhile and a half-written question after another tab", async () => {
    let land;
    ask.mockReturnValueOnce(new Promise((r) => { land = r; }));
    const page = render(<AskPanel />);
    await screen.findByText(/on this machine/);
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "revenue by region" } });
    fireEvent.click(screen.getByText("Ask"));
    page.unmount();
    land(ANSWER);
    await act(async () => {});

    const again = render(<AskPanel />);
    expect(await screen.findByText("Verified")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "now by" } });
    again.unmount();
    render(<AskPanel />);
    expect(screen.getByLabelText("Question")).toHaveValue("now by");

    // Somebody else signs in.
    sessionStorage.clear();
    document.body.innerHTML = "";
    render(<AskPanel />);
    expect(screen.queryByText("Verified")).toBeNull();
    expect(screen.getByLabelText("Question")).toHaveValue("");
    await act(async () => {});
  });

  it("calls the numbers what the metric's file does, and never by a column name", async () => {
    const name = "gross_margin_vs_last_year_pct";
    const answer = (metric) => ({ ...ANSWER, spec: { metrics: [name], dimensions: [], grain: "quarter", filters: [] }, chart: { type: "line", x: "quarter", y: [name], series: null },
      result: { columns: ["quarter", name], column_types: ["TIMESTAMP", "DOUBLE"], rows: [["2026-04-01 00:00:00", 38.945151], ["2026-07-01 00:00:00", 38.80906]] },
      metrics: [{ ...ANSWER.metrics[0], name, ...metric }] });
    for (const [metric, says] of [[{}, "Gross margin vs last year, %"], [{ label: "Margin", unit: "%" }, "Margin, %"]]) {
      ask.mockResolvedValueOnce(answer(metric));
      const { unmount } = render(<AskPanel />);
      await screen.findByText(/on this machine/);
      fireEvent.change(screen.getByLabelText("Question"), { target: { value: "margin" } });
      fireEvent.keyDown(screen.getByLabelText("Question"), { key: "Enter" });
      expect(await screen.findByRole("columnheader", { name: says })).toBeInTheDocument();
      expect(screen.getAllByRole("cell").map((c) => c.textContent)).toEqual(["Q2 2026", "38.95", "Q3 2026", "38.81"]);
      expect(document.body.textContent).not.toContain(name);
      unmount();
      startOver();
    }
  });

  it("lists earlier conversations and reads the numbers of one again", async () => {
    const { result: _numbers, freshness: _then, ...kept } = ANSWER;
    getAskConversations.mockResolvedValue({ days: 14, conversations: [
      { id: "abcdef123456", at: new Date().toISOString(), turns: [{ question: "by month", answer: kept }, { question: "revenue by region", answer: kept }] },
    ] });
    runQuery.mockResolvedValue({ ...ANSWER.result });
    render(<AskPanel />);
    fireEvent.click(await screen.findByRole("button", { name: /by month.*2 questions/ }));
    expect(await screen.findByText("north")).toBeInTheDocument();
    expect(runQuery).toHaveBeenCalledTimes(1);
    expect(runQuery).toHaveBeenCalledWith(ANSWER.sql);
    fireEvent.click(screen.getByRole("button", { name: "Show the numbers" }));
    await waitFor(() => expect(runQuery).toHaveBeenCalledTimes(2));

    ask.mockResolvedValueOnce(ANSWER);
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "and by city" } });
    fireEvent.click(screen.getByText("Ask"));
    await waitFor(() => expect(ask).toHaveBeenCalled());
    expect(ask.mock.calls[0][1]).toHaveLength(2);
    expect(ask.mock.calls[0][2].conversation).toBe("abcdef123456");
    await act(async () => {});
  });

  it("pivots a series dimension into one column per value", () => {
    const out = pivotForChart(
      { columns: ["month", "region", "revenue"], rows: [["2026-01", "n", 1], ["2026-01", "s", 2], ["2026-02", "n", 3]] },
      { x: "month", y: ["revenue"], series: "region" },
    );
    expect(out.columns).toEqual(["month", "n", "s"]);
    expect(out.rows).toEqual([["2026-01", 1, 2], ["2026-02", 3, null]]);
  });
});

describe("ChangeSetCard", () => {
  const base = {
    id: "abc123", revision: 1, source: "agent:claude", title: "only paid", status: "ready",
    files: [{ path: "transform/bronze/orders.sql", action: "modify" }], ignored: [], stale_files: [],
    report: {
      ok: true,
      checks: [{ name: "unit_tests", status: "pass", summary: "1 test(s) passed", details: [] }],
      diffs: [{ model: "bronze.orders", total_before: 4, total_after: 3, added: 0, removed: 1, modified: 0, schema_changes: [] }],
    },
  };

  it("offers Apply only when ready", async () => {
    applyChangeSet.mockResolvedValue({ ...base, status: "applied" });
    render(<ChangeSetCard changeset={base} />);
    expect(screen.getByText("Ready to apply")).toBeInTheDocument();
    expect(screen.getByText(/4 → 3 rows/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Apply"));
    expect(await screen.findByText("Applied")).toBeInTheDocument();
    expect(applyChangeSet).toHaveBeenCalledWith("abc123");
  });

  it("shows failures and hides Apply when verification failed", () => {
    const failed = {
      ...base, status: "failed",
      report: { ok: false, checks: [{ name: "bind", status: "fail", summary: "1 bind error(s)", details: [{ model: "gold.x", message: "column nope not found" }] }], diffs: [] },
    };
    render(<ChangeSetCard changeset={failed} />);
    expect(screen.getByText("Verification failed")).toBeInTheDocument();
    expect(screen.getByText(/column nope not found/)).toBeInTheDocument();
    expect(screen.queryByText("Apply")).toBeNull();
    expect(screen.getByText("Apply anyway")).toBeInTheDocument();
  });
});
