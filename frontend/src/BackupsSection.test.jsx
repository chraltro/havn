import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const api = { listBackups: vi.fn(), takeBackup: vi.fn(), getNightlyBackup: vi.fn(), setNightlyBackup: vi.fn() };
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
});
