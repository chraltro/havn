import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const api = { listBackups: vi.fn(), takeBackup: vi.fn(), getNightlyBackup: vi.fn(), setNightlyBackup: vi.fn(), putBack: vi.fn() };
let role = "admin";
vi.mock("./api", () => ({ api }));
vi.mock("./AuthContext", () => ({ useCan: () => (what) => role === "admin" || what === "write" }));

const { default: BackupsSection } = await import("./BackupsSection");
const status = { supported: true, nightly: true, at: "03:30", keep: 7, running: true, next: null, problem: null };

beforeEach(() => {
  role = "admin";
  api.listBackups.mockReset().mockResolvedValue([]);
  api.takeBackup.mockReset().mockResolvedValue({});
  api.getNightlyBackup.mockReset().mockResolvedValue(status);
  api.setNightlyBackup.mockReset().mockImplementation((b) => Promise.resolve({ ...status, ...b }));
});

describe("backups in Settings", () => {
  it("takes one now and lists it", async () => {
    render(<BackupsSection sec={{}} />);
    const button = await screen.findByRole("button", { name: "Back up now" });
    await waitFor(() => expect(button).toBeEnabled());
    api.listBackups.mockResolvedValue([{ filename: "w-1.duckdb", path: "/w-1.duckdb", timestamp: "2026-12-28T12:00:00", size_bytes: 2048, verified: true, exists: true }]);
    fireEvent.click(button);
    expect(await screen.findByText("w-1.duckdb")).toBeInTheDocument();
    expect(screen.getByText("2.0 KB")).toBeInTheDocument();
  });

  it("lets an administrator change the night, and tells an editor what it is", async () => {
    const { unmount } = render(<BackupsSection sec={{}} />);
    fireEvent.change(await screen.findByLabelText("Nightly ones to keep"), { target: { value: "14" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.setNightlyBackup).toHaveBeenCalledWith({ nightly: true, at: "03:30", keep: 14 }));
    unmount();
    role = "editor";
    api.getNightlyBackup.mockResolvedValue({ ...status, problem: "There is too little room for a backup." });
    render(<BackupsSection sec={{}} />);
    expect(await screen.findByText(/every night at 03:30/)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("too little room");
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("goes back to one after a yes, and only for an administrator", async () => {
    const one = { filename: "w-1.duckdb", path: "/b/w-1.duckdb", timestamp: "2026-12-28T12:00:00", size_bytes: 2048, verified: true, exists: true };
    api.listBackups.mockResolvedValue([one]);
    api.putBack.mockReset().mockResolvedValue({ taken: "2026-12-28 12:00", kept: { filename: "w-2.duckdb" }, alerted: [] });
    const ask = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true);
    const { unmount } = render(<BackupsSection sec={{}} showConfirm={ask} />);
    const button = await screen.findByRole("button", { name: "Go back to the backup from 2026-12-28 12:00" });
    fireEvent.click(button);
    await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
    expect(ask.mock.calls[0][1]).toContain("for everybody");
    expect(api.putBack).not.toHaveBeenCalled();
    fireEvent.click(button);
    expect(await screen.findByRole("status")).toHaveTextContent("w-2.duckdb");
    expect(api.putBack).toHaveBeenCalledWith("/b/w-1.duckdb");
    unmount();
    role = "editor";
    render(<BackupsSection sec={{}} showConfirm={ask} />);
    await screen.findByText("w-1.duckdb");
    expect(screen.queryByRole("button", { name: /Go back/ })).toBeNull();
  });
});
