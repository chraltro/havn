import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const setSecret = vi.fn();
const runStream = vi.fn();
const listUsers = vi.fn();
const updateUser = vi.fn();

vi.mock("./api", () => ({
  api: {
    // The shape GET /api/scheduler returns; tests/test_api.py checks the key.
    getScheduler: () => Promise.resolve({ scheduled_streams: [
      { name: "nightly", description: "Every night", schedule: "0 6 * * *" },
      { name: "often", schedule: "*/5 * * * *" },
    ] }),
    // The shape GET /api/scheduler/history returns, newest first.
    getSchedulerHistory: (name) => Promise.resolve({ history: name !== "nightly" ? [] : [
      { kind: "stream", name, status: "missed", started_at: null },
      { kind: "job", name, status: "success", started_at: "2026-03-04T06:00:01Z" },
      { kind: "stream", name, status: "failed", started_at: "2026-03-03T06:00:01Z" },
      { kind: "stream", name, status: "success", started_at: "2026-03-02T06:00:01Z" },
    ] }),
    runStream: (...args) => runStream(...args),
    listSecrets: () => Promise.resolve([{ key: "DB_PASSWORD", masked_value: "****" }]),
    setSecret: (...args) => setSecret(...args),
    listUsers: () => listUsers(),
    updateUser: (...args) => updateUser(...args),
    getAlertHistory: () => Promise.resolve([]),
    getLintConfig: () => Promise.resolve({ exists: false }),
    getDatabaseConfig: () => Promise.resolve({}),
  },
}));
vi.mock("./AuthContext", async (original) => ({ ...(await original()), useMe: () => ({ username: "kari", role: "admin" }) }));
vi.mock("./ThemeProvider", () => ({
  useTheme: () => ({ colorThemeId: "havn-dark", fontThemeId: "outfit-jetbrains", setColorThemeId: () => {}, setFontThemeId: () => {} }),
}));

// The panel is large and each test renders it whole (about 1 s alone), which
// ran into the default 5 s limit when the full suite loads the machine.
vi.setConfig({ testTimeout: 20000 });

const { default: SettingsPanel } = await import("./SettingsPanel");

beforeEach(() => {
  setSecret.mockReset().mockResolvedValue({});
  runStream.mockReset();
  listUsers.mockReset().mockResolvedValue([]);
  updateUser.mockReset().mockResolvedValue({});
});

function addSecret(key) {
  fireEvent.change(screen.getByLabelText("Secret key"), { target: { value: key } });
  fireEvent.change(screen.getByLabelText("Secret value"), { target: { value: "hunter2" } });
  fireEvent.click(screen.getByRole("button", { name: "Add secret" }));
}

describe("SettingsPanel", () => {
  it("lists the streams that have a schedule", async () => {
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const nightly = (await screen.findByText("nightly")).closest("tr");
    expect(nightly.textContent).toContain("Every night");
    expect(nightly.textContent).toContain("Daily at 06:00");
    expect(screen.getByText("often").closest("tr").textContent).toContain("*/5 * * * *");
  });

  it("shows when the schedule last ran a stream and how it went", async () => {
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const nightly = (await screen.findByText("nightly")).closest("tr");
    expect(nightly.textContent).toContain(new Date("2026-03-03T06:00:01Z").toLocaleString());
    expect(nightly.textContent).toContain("failed");
    expect(screen.getByText("often").closest("tr").textContent).toContain("––");
  });

  it("asks before overwriting a secret that already exists", async () => {
    const showConfirm = vi.fn().mockResolvedValue(false);
    render(<SettingsPanel showConfirm={showConfirm} />);
    await screen.findByText("DB_PASSWORD");

    addSecret("DB_PASSWORD");

    await waitFor(() => expect(showConfirm).toHaveBeenCalledTimes(1));
    expect(showConfirm.mock.calls[0][1]).toContain("DB_PASSWORD");
    expect(setSecret).not.toHaveBeenCalled();
  });

  it("adds a new secret without asking", async () => {
    const showConfirm = vi.fn();
    render(<SettingsPanel showConfirm={showConfirm} />);
    await screen.findByText("DB_PASSWORD");

    addSecret("API_TOKEN");

    await waitFor(() => expect(setSecret).toHaveBeenCalledWith("API_TOKEN", "hunter2"));
    expect(showConfirm).not.toHaveBeenCalled();
  });

  it("shows why a scheduler Run now failed", async () => {
    runStream.mockRejectedValue(new Error("a pipeline is already running"));
    render(<SettingsPanel showConfirm={vi.fn()} />);

    fireEvent.click((await screen.findAllByRole("button", { name: "Run now" }))[0]);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("nightly");
    expect(alert.textContent).toContain("a pipeline is already running");
  });

  it("does not let the only administrator be changed or deleted", async () => {
    listUsers.mockResolvedValue([{ username: "kari", role: "admin" }, { username: "ola", role: "viewer" }]);
    render(<SettingsPanel showConfirm={vi.fn()} />);
    expect(await screen.findByLabelText("Role of kari")).toBeDisabled();
    expect(screen.getByLabelText("Role of ola")).toBeEnabled();
    const remove = screen.getAllByRole("button", { name: "Delete" }).filter((b) => b.closest("tr")?.textContent.includes("kari"));
    expect(remove[0]).toBeDisabled();
  });

  it("asks before administrators change their own role", async () => {
    listUsers.mockResolvedValue([{ username: "kari", role: "admin" }, { username: "ola", role: "admin" }]);
    const ask = vi.fn().mockResolvedValue(false);
    render(<SettingsPanel showConfirm={ask} />);
    fireEvent.change(await screen.findByLabelText("Role of kari"), { target: { value: "viewer" } });
    await waitFor(() => expect(ask).toHaveBeenCalled());
    expect(ask.mock.calls[0][1]).toContain("You will be a viewer and lose access");
    expect(updateUser).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Role of ola"), { target: { value: "viewer" } });
    await waitFor(() => expect(updateUser).toHaveBeenCalledWith("ola", { role: "viewer" }));
    expect(ask).toHaveBeenCalledTimes(1);
  });
});
