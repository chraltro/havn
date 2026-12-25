import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const setSecret = vi.fn();
const runStream = vi.fn();

vi.mock("./api", () => ({
  api: {
    // The shape GET /api/scheduler returns; tests/test_api.py checks the key.
    getScheduler: () => Promise.resolve({ scheduled_streams: [
      { name: "nightly", description: "Every night", schedule: "0 6 * * *" },
      { name: "often", schedule: "*/5 * * * *" },
    ] }),
    getHistory: () => Promise.resolve([]),
    runStream: (...args) => runStream(...args),
    listSecrets: () => Promise.resolve([{ key: "DB_PASSWORD", masked_value: "****" }]),
    setSecret: (...args) => setSecret(...args),
    listUsers: () => Promise.resolve([]),
    getAlertHistory: () => Promise.resolve([]),
    getLintConfig: () => Promise.resolve({ exists: false }),
    getDatabaseConfig: () => Promise.resolve({}),
  },
}));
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
});
