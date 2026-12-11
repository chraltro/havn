import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";

const getGovernance = vi.fn();
const listRowPolicies = vi.fn();
const auth = { authEnabled: true, currentUser: { username: "astrid", role: "admin" } };

vi.mock("./api", () => ({
  api: {
    getGovernance: (...a) => getGovernance(...a),
    listRowPolicies: (...a) => listRowPolicies(...a),
    listTables: () => Promise.resolve([]),
    listUsers: () => Promise.resolve([]),
  },
}));
vi.mock("./AuthContext", () => ({ useAuth: () => auth }));

const { default: GovernancePanel } = await import("./GovernancePanel");

beforeEach(() => {
  auth.currentUser = { username: "astrid", role: "admin" };
  getGovernance.mockReset().mockResolvedValue({ classifications: [], row_policies: [], declassified: [], notes: [] });
  listRowPolicies.mockReset().mockResolvedValue([]);
});

describe("GovernancePanel load errors", () => {
  it("does not tell an admin that every row is visible when the policies failed to load", async () => {
    listRowPolicies.mockRejectedValueOnce(new Error("policy store locked"));
    render(<GovernancePanel showConfirm={vi.fn()} />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load row policies: policy store locked");
    expect(screen.queryByText(/No row policies yet/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/No row policies yet/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not tell a viewer that no policy is in effect when the summary failed to load", async () => {
    auth.currentUser = { username: "ingrid", role: "viewer" };
    getGovernance.mockRejectedValueOnce(new Error("summary unavailable"));
    render(<GovernancePanel showConfirm={vi.fn()} />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load the governance summary: summary unavailable");
    expect(screen.queryByText("No row policies are in effect.")).toBeNull();
  });
});
