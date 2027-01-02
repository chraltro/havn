import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("./api", () => ({
  onWrite: new Set(),
  api: {
    getFreshness: () => Promise.resolve([
      { model: "silver.b", last_run_at: "2026-10-01 06:00:00", hours_since_run: 2, is_stale: false, row_count: 5 },
      { model: "silver.a", last_run_at: "2026-10-01 05:00:00", hours_since_run: 30, is_stale: true, row_count: 9 },
    ]),
    getProfiles: () => Promise.resolve([]),
    getAssertions: () => Promise.resolve([
      { model: "gold.orders", expression: "row_count > 0", passed: false, detail: "0 rows", checked_at: "2026-10-01" },
      { model: "gold.staff", expression: "unique(id)", passed: null, not_run: "The last build failed", detail: null, checked_at: "2026-09-30" },
      { model: "gold.shop", expression: "unique(id)", passed: true, not_run: null, detail: null, checked_at: "2026-10-01" },
    ]),
    getContracts: () => Promise.resolve([]),
    getContractHistory: () => Promise.resolve([]),
    getAnomalies: () => Promise.resolve([]),
    getUnitTests: () => Promise.resolve({ tests: [] }),
    getSentinelSources: () => Promise.resolve([]),
    getWatchedNumbers: () => Promise.resolve({ enabled: true, lookback: 30, threshold: 2, builds_needed: 4, models: [{ model: "gold.pay", builds: 2, summed: ["salary_cost"], not_summed: ["employee_id"] }] }),
  },
}));
vi.mock("./PipelineContext", () => ({ usePipeline: () => ({ addOutput: vi.fn(), runContracts: vi.fn() }) }));

const { default: QualityPanel } = await import("./QualityPanel");

describe("QualityPanel", () => {
  it("switches views with a real tab list and opens failures from the keyboard", async () => {
    render(<QualityPanel addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: "Freshness" }));
    await screen.findByText("silver.a");

    const assertions = screen.getByRole("tab", { name: "Assertions" });
    expect(screen.getByRole("tab", { name: "Freshness" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(assertions);
    expect(assertions.getAttribute("aria-selected")).toBe("true");

    // The expander is a real button: Enter/Space work natively.
    const expander = screen.getByRole("button", { name: /gold\.orders/ });
    expect(expander.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(expander);
    expect(expander.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("0 rows")).toBeInTheDocument();
  });

  it("sorts from header buttons and says which way", async () => {
    render(<QualityPanel addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: "Freshness" }));
    await screen.findByText("silver.a");

    const hours = screen.getByRole("button", { name: "Hours Ago" });
    fireEvent.click(hours);
    expect(hours.closest("th").getAttribute("aria-sort")).toBe("ascending");
    const rows = screen.getAllByRole("row").slice(1).map((r) => r.cells[0].textContent);
    expect(rows).toEqual(["silver.b", "silver.a"]);
  });

  it("opens on every kind of check, and says what the watch on numbers looks at", async () => {
    render(<QualityPanel addOutput={vi.fn()} />);
    expect(screen.getByRole("tab", { name: "All checks" }).getAttribute("aria-selected")).toBe("true");
    expect((await screen.findAllByText("Unusual numbers")).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("tab", { name: "Anomalies" }));
    const row = await screen.findByRole("row", { name: /gold\.pay/ });
    expect([...row.cells].map((c) => c.textContent)).toEqual(["gold.pay", "2 of 4 needed", "salary_cost", "employee_id"]);
  });

  it("does not count a check that did not run as passed", async () => {
    render(<QualityPanel addOutput={vi.fn()} />);
    const row = (await screen.findByRole("button", { name: "Assertions", hidden: true })).closest("tr");
    await waitFor(() => expect(row).toHaveTextContent("1 failed, 1 not run, 1 holds"));
    fireEvent.click(screen.getByRole("tab", { name: "Assertions" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Filter by assertion status" }), { target: { value: "not_run" } });
    expect(screen.queryByRole("button", { name: /gold\.orders/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /gold\.staff/ }));
    expect(screen.getByText("The last build failed")).toBeInTheDocument();
    expect(screen.queryByText("PASS")).toBeNull();
  });
});
