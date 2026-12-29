import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import React from "react";

const getBranchNumbers = vi.fn();
const setBranchWarehouses = vi.fn(() => Promise.resolve({}));
const gitCheckout = vi.fn(() => Promise.resolve({}));
vi.mock("./api", () => ({ api: {
  getBranchNumbers: (...a) => getBranchNumbers(...a),
  setBranchWarehouses: (...a) => setBranchWarehouses(...a),
  gitCheckout: (...a) => gitCheckout(...a),
} }));

import NumbersFrom, { runsSentence } from "./NumbersFrom";

const base = { in_repo: true, branch: "feature/hr", main: "master", shared: true, undecided: true, ahead: 6, behind: 0, uncommitted: 0, unlike: ["gold.a", "gold.b"], sign_in: false };

describe("NumbersFrom", () => {
  beforeEach(() => { getBranchNumbers.mockReset(); setBranchWarehouses.mockClear(); gitCheckout.mockClear(); });

  it("says how a branch stands to the main one", () => {
    expect(runsSentence(base)).toBe("This server runs feature/hr, 6 commits ahead of master.");
    expect(runsSentence({ ...base, ahead: 1, behind: 2 })).toBe("This server runs feature/hr, 1 commit ahead of and 2 behind master.");
    expect(runsSentence({ ...base, ahead: 0, behind: 1 })).toBe("This server runs feature/hr, 1 commit behind master.");
    expect(runsSentence({ ...base, ahead: 0 })).toBe("This server runs feature/hr.");
  });

  it("names the tables that come from other work, and asks about a database for each branch", async () => {
    getBranchNumbers.mockResolvedValue(base);
    render(<NumbersFrom />);
    expect(await screen.findByText(/6 commits ahead of master/)).toBeTruthy();
    expect(screen.getByText("gold.a, gold.b")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Give each branch its own" }));
    await waitFor(() => expect(setBranchWarehouses).toHaveBeenCalledWith(true));
  });

  it("does not ask where it would change nothing", async () => {
    getBranchNumbers.mockResolvedValue({ ...base, sign_in: true });
    render(<NumbersFrom />);
    await screen.findByText(/one database for all branches/);
    expect(screen.queryByRole("button", { name: "Give each branch its own" })).toBeNull();
  });

  it("says what starts by itself on a server with sign-in", async () => {
    getBranchNumbers.mockResolvedValue({ ...base, sign_in: true, starts: { branch: "master", error: null } });
    render(<NumbersFrom />);
    expect(await screen.findByText("What starts by itself runs master as it is committed.")).toBeTruthy();
    expect(screen.getByText(/What is built by hand writes its work into the database everybody reads/)).toBeTruthy();
  });

  it("goes back to the main branch after a question", async () => {
    getBranchNumbers.mockResolvedValue(base);
    const showConfirm = vi.fn(() => Promise.resolve(true));
    render(<NumbersFrom showConfirm={showConfirm} />);
    fireEvent.click(await screen.findByRole("button", { name: "Switch this server to master" }));
    await waitFor(() => expect(gitCheckout).toHaveBeenCalledWith("master"));
  });

  it("is quiet where asked, with nothing to say", async () => {
    getBranchNumbers.mockResolvedValue({ ...base, branch: "master", shared: false, unlike: [] });
    const { container } = render(<NumbersFrom quiet />);
    await waitFor(() => expect(getBranchNumbers).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("does not guess when the tables cannot be told", async () => {
    getBranchNumbers.mockResolvedValue({ ...base, branch: "master", shared: false, undecided: false, unlike: null });
    render(<NumbersFrom />);
    expect(await screen.findByText(/is not known/)).toBeTruthy();
  });
});
