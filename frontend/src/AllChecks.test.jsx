import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";

const getUnitTests = vi.fn();
vi.mock("./api", () => ({ api: { getUnitTests: () => getUnitTests(), getSentinelSources: () => Promise.resolve([
  { name: "landing.orders", exists: true, checked_at: "2026-10-01T06:00:00", changes: 2, breaking: true },
  { name: "landing.new", exists: true, checked_at: null, changes: 0, breaking: false },
  { name: "landing.gone", exists: false, checked_at: null },
]) } }));
const { default: AllChecks, allChecks } = await import("./AllChecks");

const styles = { badge: () => ({}) };
const checks = {
  assertions: [
    { model: "gold.pay", expression: "unique(id)", passed: true, checked_at: "2026-10-01T06:00:00" },
    { model: "gold.pay", expression: "row_count > 9", passed: false, detail: "4 rows", severity: "error", checked_at: "2026-10-02T06:00:00" },
  ],
  contracts: [{ model: "gold.pay", name: "pay_monthly", passed: null }],
  watched: { enabled: true, builds_needed: 4, models: [{ model: "gold.pay", builds: 9, summed: ["cost"], not_summed: [] }] },
  anomalies: [{ model: "gold.pay", detected_at: new Date().toISOString(), message: "sum(cost) up 20%" }, { model: "gold.pay", detected_at: "2020-01-01", message: "last year" }],
  freshness: [{ model: "gold.pay", is_stale: false, last_run_at: "2026-10-02T06:00:00" }],
};

describe("AllChecks", () => {
  it("lists every kind of check with when it ran and how it went, what failed first", async () => {
    getUnitTests.mockResolvedValue({ tests: [{ model: "gold.pay", name: "adds up", last: { status: "pass", at: "2026-10-01T06:00:00" } }] });
    const go = vi.fn();
    render(<AllChecks {...checks} failures={[]} onNavigate={go} styles={styles} />);
    await screen.findByText("adds up");
    const [kinds, list] = screen.getAllByRole("table");
    expect(within(kinds).getAllByRole("row").slice(1).map((r) => `${r.cells[0].textContent}: ${r.cells[3].textContent}`)).toEqual([
      "Assertions: 1 failed, 1 holds", "Contracts: 1 not run", "Unit tests: 1 holds", "Unusual numbers: 1 warning", "Schema drift: 1 failed, 1 not run", "Freshness: 1 holds",
    ]);
    const rows = within(list).getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(rows[0]).toContain("row_count > 9Failed 4 rows");
    expect(rows.find((r) => r.includes("sum(cost)"))).not.toContain("last year");
    expect(rows.some((r) => r.includes("landing.gone"))).toBe(false);
    fireEvent.click(within(kinds).getByRole("button", { name: "Schema drift" }));
    expect(go).toHaveBeenCalledWith("Schema drift");
    fireEvent.change(screen.getByRole("combobox", { name: "Result of the check" }), { target: { value: "fail" } });
    expect(within(list).getAllByRole("row")).toHaveLength(3);
  });

  it("does not say there are none of what it could not read", async () => {
    getUnitTests.mockRejectedValue(new Error("down"));
    render(<AllChecks failures={["assertion"]} styles={styles} />);
    await waitFor(() => expect(screen.getAllByText("Could not be read")).toHaveLength(2));
  });

  it("says that a model is too new to know what is strange", () => {
    const [row] = allChecks({ watched: { enabled: true, builds_needed: 4, models: [{ model: "a.b", builds: 1, summed: [] }] } });
    expect(row).toMatchObject({ status: "not_run", says: "Starts after 4 builds (1 so far)" });
  });
});
