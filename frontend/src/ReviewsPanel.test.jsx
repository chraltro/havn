import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";

const createPr = vi.fn(() => Promise.resolve({}));

const PR = {
  id: "PR-1", title: "Only paid orders", description: "", status: "open", author: "astrid",
  head_ref: "feature/paid", base_ref: "main", approvers: [], current_approvers: [], change_requesters: [],
  comments: [], created_at: null, require_approval: true,
};

vi.mock("./api", () => ({
  api: {
    listPrs: () => Promise.resolve([PR]),
    getPrStateStatus: () => Promise.resolve({ is_git_repo: true, dirty: false, unpushed_count: 0 }),
    createPr: (...args) => createPr(...args),
    getGitStatus: () => Promise.resolve({ is_git_repo: true }),
    getGitBranches: () => Promise.resolve([
      { name: "feature/hr", is_current: true, is_remote: false, is_default: false },
      { name: "master", is_current: false, is_remote: false, is_default: true },
    ]),
  },
}));
vi.mock("./AuthContext", () => ({ useAuth: () => ({ authEnabled: true, currentUser: { username: "astrid" } }) }));

const { default: ReviewsPanel } = await import("./ReviewsPanel");

describe("ReviewsPanel", () => {
  it("filters by status with a real tab list", async () => {
    render(<ReviewsPanel />);
    await screen.findByText("Only paid orders");
    const merged = screen.getByRole("tab", { name: "Merged" });
    expect(screen.getByRole("tab", { name: "Open" }).getAttribute("aria-selected")).toBe("true");

    fireEvent.click(merged);
    expect(merged.getAttribute("aria-selected")).toBe("true");
    expect(screen.queryByText("Only paid orders")).toBeNull();
  });

  it("opens a change on the one page where it is read and approved", async () => {
    const onNavigate = vi.fn();
    render(<ReviewsPanel onNavigate={onNavigate} />);
    fireEvent.keyDown(await screen.findByRole("button", { name: /Open pull request PR-1/ }), { key: "Enter" });
    expect(onNavigate).toHaveBeenCalledWith("Ship:PR-1");
  });

  it("suggests branches that exist, and signs with the person who is signed in", async () => {
    render(<ReviewsPanel onNavigate={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "+ New pull request" }));
    await waitFor(() => expect(screen.getByLabelText("Base branch").value).toBe("master"));
    expect(screen.getByLabelText("Head branch").value).toBe("feature/hr");
    expect(screen.queryByRole("textbox", { name: "Author" })).toBeNull();

    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "HR" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create pull request" })); });
    expect(createPr).toHaveBeenCalledWith({ title: "HR", description: "", head_ref: "feature/hr", base_ref: "master", require_approval: true });
  });
});
