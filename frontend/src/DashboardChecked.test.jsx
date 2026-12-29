import { describe, expect, it, vi } from "vitest";
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";

const dashboardChecked = vi.fn();
const checkDashboard = vi.fn();
vi.mock("./api", () => ({ api: { dashboardChecked: (...a) => dashboardChecked(...a), checkDashboard: (...a) => checkDashboard(...a) } }));
const { default: DashboardChecked } = await import("./DashboardChecked");
const Item = ({ onClick, children }) => <button onClick={onClick}>{children}</button>;

describe("who has checked the numbers", () => {
  it("lets an editor put their name there and take it away", async () => {
    dashboardChecked.mockResolvedValue({ signed: null });
    checkDashboard.mockResolvedValue({ signed: { name: "Kari", at: "2026-12-01T10:00:00Z", holds: true } });
    render(<DashboardChecked dashboardId="d1" canWrite Item={Item} />);
    fireEvent.click(await screen.findByText("I have checked the numbers"));
    expect(checkDashboard).toHaveBeenCalledWith("d1", true);
    expect(await screen.findByText("Checked by Kari, 1 Dec 2026")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Take the name away"));
    expect(checkDashboard).toHaveBeenLastCalledWith("d1", false);
  });

  it("says that the numbers have changed, and shows a reader no button", async () => {
    dashboardChecked.mockResolvedValue({ signed: { name: "Kari", at: "2026-12-01T10:00:00Z", holds: false } });
    render(<DashboardChecked dashboardId="d1" Item={Item} />);
    expect(await screen.findByText(/Kari checked them 1 Dec 2026, and how they are worked out has changed since/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
