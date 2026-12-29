import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import RunSummary, { concerns, failedThings } from "./RunSummary";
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

  it.each(["error", "failed", "failure", "timeout", "something new"])("is red for a script that ended with %s", (status) => {
    const { output, summary } = run([
      ["start", { operation: "script", label: "ingest/load.py" }],
      ["script_output", { line: '  File "ingest/load.py", line 3, in <module>' }],
      ["script_output", { line: '  File "/usr/lib/python3/x.py", line 90, in y' }],
      ["complete", { operation: "script", status, error: "Catalog Error: no such table", script_path: "ingest/load.py", duration_seconds: 0.3 }],
    ]);
    expect(summary.status).toBe("failed");
    expect(summary.errors).toBe(1);
    expect(summary.failures[0]).toMatchObject({ name: "ingest/load.py", error: "Catalog Error: no such table", file: "ingest/load.py" });
    expect(output.at(-1)).toEqual(["error", "Failed load.py: 0.3s"]);
    expect(output.map(([, m]) => m).join()).not.toMatch(/Ingested/);
  });

  it("opens a script at the line of its own that failed", () => {
    const { summary } = run([
      ["script_output", { line: '  File "ingest/load.py", line 3, in <module>' }],
      ["script_output", { line: '  File "/usr/lib/python3/x.py", line 90, in y' }],
      ["complete", { operation: "script", status: "error", error: "x", script_path: "ingest/load.py" }],
    ]);
    expect(summary.failures[0].line).toBe(3);
  });

  it("is green for a script that went well or was left out because it ran before", () => {
    for (const status of ["success", "skipped"]) {
      expect(run([["complete", { operation: "script", status, script_path: "ingest/load.py" }]]).summary.status).toBe("success");
    }
    const { summary } = run([["complete", { operation: "script", status: "skipped", error: "Circuit breaker OPEN", script_path: "ingest/load.py" }]]);
    expect(summary.status).toBe("failed");
  });

  it("names the contract that failed", () => {
    const { summary } = run([
      ["contract_result", { contract_name: "orders", model: "gold.x", passed: false, assertions: [{ expression: "row_count > 0", passed: false, detail: "got 0" }] }],
      ["complete", { operation: "contracts", status: "success", total: 1, passed: 0, failed: 1 }],
    ]);
    expect(summary.status).toBe("failed");
    expect(summary.failures).toEqual([{ name: "orders", error: "row_count > 0: got 0" }]);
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

describe("what a build tells about its checks", () => {
  function run(events) {
    let summary;
    const lines = [];
    const feed = createEventProcessor((_t, m) => lines.push(m), () => {}, () => {}, (s) => { summary = s; }, () => {});
    for (const [event, data] of events) feed(event, data);
    return { summary, lines };
  }
  const built = (name, checks) => ["model_end", { name, action: "transform", status: "built", row_count: 3, duration_ms: 5, checks }];
  const done = (status) => ["complete", { status, operation: "transform", duration_seconds: 1 }];

  it("counts them in the line of each model and on the card", () => {
    const { summary, lines } = run([built("silver.a", { passed: 7, failed: 0 }), built("silver.b", { passed: 2, failed: 0 }), done("success")]);
    expect(lines).toContain("Built silver.a: 3 rows (5ms), 7 checks passed");
    render(<RunSummary summary={summary} onNavigate={() => {}} onDismiss={() => {}} />);
    expect(screen.getByRole("button", { name: "9 checks passed" })).toBeInTheDocument();
  });

  it("says so when there were none", () => {
    const { summary } = run([built("silver.a", null), done("success")]);
    render(<RunSummary summary={summary} onNavigate={() => {}} onDismiss={() => {}} />);
    expect(screen.getByText("no checks on it")).toBeInTheDocument();
  });

  it("keeps the lines of DuckDB's excerpt, opens the file there, and belongs to the file that failed", () => {
    const error = "bronze.x is not built yet.\n\nLINE 19: FROM bronze.x AS e\n             ^^^^^^^^";
    const { summary } = run([["model_end", { name: "silver.m", action: "transform", status: "error", error }], done("failed")]);
    const open = vi.fn();
    const { container } = render(<RunSummary summary={summary} onNavigate={() => {}} onDismiss={() => {}} onOpenFailure={open} />);
    expect(container.querySelector("pre").textContent).toBe("LINE 19: FROM bronze.x AS e\n             ^^^^^^^^");
    fireEvent.click(screen.getByRole("button", { name: "silver.m:19" }));
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ line: 19 }));
    expect(concerns(summary, "silver.m")).toBe(true);
    expect(concerns(summary, "bronze.x")).toBe(false);
  });
});
