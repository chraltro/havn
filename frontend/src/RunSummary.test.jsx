import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import RunSummary, { failedThings } from "./RunSummary";
import { createEventProcessor } from "./PipelineContext";

const typo = [
  { name: "silver.overdue_invoices", error: "Column 'due_dat' not found in table 'bronze.acc_invoice'" },
  { name: "silver.overdue_invoices", error: "bind error: Values list \"i\" does not have a column named \"due_dat\"", line: 26 },
  { name: "gold.overdue_by_customer", error: "bind error: upstream silver.overdue_invoices failed to bind" },
];
const failedRun = { type: "stream", status: "failed", models: [], totalRows: 0, duration: 500, errors: 0, failures: typo };

describe("what failed in a run", () => {
  it("names each thing once, with its first reason and the line that was given", () => {
    expect(failedThings(typo)).toEqual([
      { name: "silver.overdue_invoices", error: "Column 'due_dat' not found in table 'bronze.acc_invoice'", line: 26 },
    ]);
  });

  it("keeps what only followed from another failure when nothing else is known", () => {
    expect(failedThings([typo[2]])).toEqual([typo[2]]);
  });

  it("is nothing for a run that reported nothing", () => {
    expect(failedThings(undefined)).toEqual([]);
  });
});

describe("the card after a run", () => {
  it("says which model failed and why, and opens it", () => {
    const open = vi.fn();
    render(<RunSummary summary={failedRun} onNavigate={() => {}} onDismiss={() => {}} onOpenFailure={open} />);
    expect(screen.getByText("Pipeline Failed")).toBeInTheDocument();
    expect(screen.getByText("Column 'due_dat' not found in table 'bronze.acc_invoice'")).toBeInTheDocument();
    expect(screen.queryByText(/upstream silver.overdue_invoices failed/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "silver.overdue_invoices:26" }));
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ name: "silver.overdue_invoices", line: 26 }));
  });

  it("says how many more there are past the first three", () => {
    const many = ["a", "b", "c", "d", "e"].map((n) => ({ name: `gold.${n}`, error: `no ${n}` }));
    render(<RunSummary summary={{ ...failedRun, failures: many }} onNavigate={() => {}} onDismiss={() => {}} />);
    expect(screen.getByText("no c")).toBeInTheDocument();
    expect(screen.queryByText("no d")).toBeNull();
    expect(screen.getByText("and 2 more in the output below")).toBeInTheDocument();
  });

  it("shows no failures on a run that went well", () => {
    render(<RunSummary summary={{ ...failedRun, status: "success", failures: [] }} onNavigate={() => {}} onDismiss={() => {}} />);
    expect(screen.getByText("Pipeline Complete")).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
  });
});

describe("a run stopped by the check before the build", () => {
  function run(events) {
    const output = [];
    let summary = null;
    const processor = createEventProcessor(
      (type, message) => output.push([type, message]),
      () => {}, () => {}, (s) => { summary = s; }, () => {},
    );
    for (const [event, data] of events) processor(event, data);
    return { output, summary };
  }

  it("puts what the check found in the output and on the summary", () => {
    const { output, summary } = run([
      ["start", { label: "Pipeline (transform)", total: 27 }],
      ["validation", { model: "silver.overdue_invoices", severity: "error", message: "Column 'due_dat' not found", line: 26 }],
      ["validation", { model: "", severity: "warning", message: "gold.magnitude_frequency: not bound" }],
      ["complete", { stream: "pipeline", status: "failed", duration_seconds: 0.5 }],
    ]);
    expect(output).toContainEqual(["error", "silver.overdue_invoices:26: Column 'due_dat' not found"]);
    expect(output).toContainEqual(["warn", "gold.magnitude_frequency: not bound"]);
    expect(summary.status).toBe("failed");
    expect(summary.failures).toEqual([{ name: "silver.overdue_invoices", error: "Column 'due_dat' not found", line: 26 }]);
  });

  it("keeps the reason a model gave when it failed while building", () => {
    const { summary } = run([
      ["start", { label: "Transform", total: 1 }],
      ["model_end", { name: "gold.x", action: "transform", status: "error", error: "Binder Error: no such column" }],
      ["complete", { operation: "transform", status: "failed", duration_seconds: 0.1 }],
    ]);
    expect(summary.failures).toEqual([{ name: "gold.x", error: "Binder Error: no such column" }]);
  });

  it("names the script that failed with the file to open", () => {
    const { summary } = run([
      ["start", { label: "Pipeline", total: 1 }],
      ["model_end", { name: "connector.py", action: "ingest", status: "error", error: "401 from the server" }],
      ["complete", { stream: "pipeline", status: "failed", duration_seconds: 0.1 }],
    ]);
    expect(summary.failures).toEqual([{ name: "ingest/connector.py", error: "401 from the server", file: "ingest/connector.py" }]);
  });
});
