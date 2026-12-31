import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { clockText } from "./timeAgo";

const setSecret = vi.fn();
const runStream = vi.fn();
const getAlertSettings = vi.fn();
const saveAlertSettings = vi.fn();
const MODEL = {
  model: "claude-opus-5-5", effort: "low", efforts: ["low", "medium", "high", "xhigh", "max"],
  models: [{ id: "claude-opus-5-5", name: "Opus 5.5" }, { id: "claude-haiku-5-5", name: "Haiku 5.5" }],
};
const updateModel = vi.fn((choice) => Promise.resolve({ ...MODEL, ...choice }));

vi.mock("./api", () => ({
  api: {
    // The shape GET /api/scheduler/starts returns; tests/test_what_starts_by_itself.py checks it.
    getStarts: () => Promise.resolve({ scheduler_runs: true, starts: [
      { kind: "stream", name: "nightly", description: "Every night", when: ["0 6 * * *"], timezone: "Asia/Tokyo", on: true, problem: null,
        next_run: "2026-03-04T21:00:00Z", last_run: "2026-03-03T06:00:01Z", last_status: "failed" },
      { kind: "stream", name: "often", description: "", when: ["*/5 * * * *"], timezone: "server time, UTC+01:00", on: true, problem: null, next_run: null, last_run: null, last_status: null },
      { kind: "job", name: "Totals", description: "", when: ["after Load"], timezone: null, on: true, problem: null, next_run: null, last_run: null, last_status: null },
      { kind: "job", name: "Rest", description: "", when: ["0 7 * * *"], timezone: null, on: false, paused: true, problem: null, next_run: null, last_run: null, last_status: null },
      { kind: "backup", name: "Nightly backup", description: "", when: ["every night at 03:30"], timezone: "Europe/Oslo", on: true, problem: null, next_run: null, last_run: null, last_status: null },
    ] }),
    runStream: (...args) => runStream(...args),
    listSecrets: () => Promise.resolve([{ key: "DB_PASSWORD", masked_value: "********", is_set: true, changed_by: "kari", changed_at: "2026-12-28T13:58:59.466935Z" }]),
    setSecret: (...args) => setSecret(...args),
    getAlertHistory: () => Promise.resolve([]),
    getAlertSettings: () => getAlertSettings(),
    saveAlertSettings: (...args) => saveAlertSettings(...args),
    getLintConfig: () => Promise.resolve({ exists: false }),
    listBackups: () => Promise.resolve([]),
    getCurrency: () => Promise.resolve({ set: null, used: "NOK" }),
    getModel: () => Promise.resolve(MODEL),
    updateModel: (choice) => updateModel(choice),
    getDatabaseConfig: () => Promise.resolve({}),
  },
}));
// As one person has it: the sections for several are tried where they are.
vi.mock("./parts", () => ({ together: {} }));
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
  saveAlertSettings.mockReset();
  getAlertSettings.mockReset().mockResolvedValue({
    told: [], addresses: { slack: null, webhook: null }, on_success: true, on_failure: true, on_assertion_failure: true });
});

/** The page with some of its sections open. */
function show(names, showConfirm = vi.fn()) {
  render(<SettingsPanel showConfirm={showConfirm} />);
  for (const name of names) fireEvent.click(screen.getByRole("button", { name }));
}

function addSecret(key) {
  fireEvent.change(screen.getByLabelText("Secret key"), { target: { value: key } });
  fireEvent.change(screen.getByLabelText("Secret value"), { target: { value: "hunter2" } });
  fireEvent.click(screen.getByRole("button", { name: "Add secret" }));
}

describe("SettingsPanel", () => {
  it("lists everything that starts by itself, with its time zone", async () => {
    show(["Scheduler"]);
    const nightly = (await screen.findByText("nightly")).closest("tr");
    expect(nightly.textContent).toContain("Every night");
    expect(nightly.textContent).toMatch(/06:00/);
    expect(nightly.textContent).toContain("Asia/Tokyo");
    expect(nightly.textContent).toMatch(/Thu.* 5 Mar.* 06:00/);
    expect(screen.getByText("Totals").closest("tr").textContent).toContain("When Load has succeeded");
    expect(screen.getByText("Rest").closest("tr").textContent).toContain("Paused");
    expect(screen.getByText("Nightly backup").closest("tr").textContent).toContain("every night at 03:30");
    expect(screen.getByText("often").closest("tr").textContent).toContain("*/5 * * * *");
  });

  it("shows when the schedule last ran a stream and how it went", async () => {
    show(["Scheduler"]);
    const nightly = (await screen.findByText("nightly")).closest("tr");
    expect(nightly.textContent).toContain(clockText("2026-03-03T06:00:01Z"));
    expect(nightly.textContent).toContain("failed");
    expect(screen.getByText("often").closest("tr").textContent).toContain("––");
  });

  it("asks before overwriting a secret that already exists", async () => {
    const showConfirm = vi.fn().mockResolvedValue(false);
    show(["Secrets"], showConfirm);
    await screen.findByText("DB_PASSWORD");

    addSecret("DB_PASSWORD");

    await waitFor(() => expect(showConfirm).toHaveBeenCalledTimes(1));
    expect(showConfirm.mock.calls[0][1]).toContain("DB_PASSWORD");
    expect(setSecret).not.toHaveBeenCalled();
  });

  it("adds a new secret without asking", async () => {
    const showConfirm = vi.fn();
    show(["Secrets"], showConfirm);
    await screen.findByText("DB_PASSWORD");

    addSecret("API_TOKEN");

    await waitFor(() => expect(setSecret).toHaveBeenCalledWith("API_TOKEN", "hunter2"));
    expect(showConfirm).not.toHaveBeenCalled();
  });

  it("shows why a scheduler Run now failed", async () => {
    runStream.mockRejectedValue(new Error("a pipeline is already running"));
    show(["Scheduler"]);

    fireEvent.click((await screen.findAllByRole("button", { name: "Run now" }))[0]);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("nightly");
    expect(alert.textContent).toContain("a pipeline is already running");
  });
});

describe("The Settings page", () => {
  it("is a list of titles, with nothing about people where there is one", () => {
    show([]);
    const names = screen.getAllByRole("button").map((b) => b.textContent);
    expect(names).toEqual(["Secrets", "Alerts", "Scheduler", "Backups", "SQLFluff Config", "Resources", "Language model", "What havn should remember", "Currency", "Language", "Colors and fonts", "Tips and guide"]);
    expect(document.querySelector(".havn-setting-body")).toBeNull();
  });

  it("opens a section under its title and closes it again, and leaves the others as they are", async () => {
    show(["Secrets", "Currency"]);
    expect(await screen.findByText("DB_PASSWORD")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Currency" }));
    expect(screen.queryByLabelText("Currency code")).toBeNull();
    expect(screen.getByText("DB_PASSWORD")).toBeInTheDocument();
  });

  it("opens the section the search box leads to", async () => {
    show([]);
    fireEvent(window, new CustomEvent("havn-subtab", { detail: { tab: "Settings", subTab: "secrets" } }));
    expect(await screen.findByText("DB_PASSWORD")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Secrets" })).toHaveFocus();
  });

  it("saves the model and how much it thinks as soon as one is chosen", async () => {
    show(["Language model"]);
    fireEvent.change(await screen.findByLabelText("Thinking"), { target: { value: "high" } });
    await waitFor(() => expect(updateModel).toHaveBeenCalledWith({ model: "claude-opus-5-5", effort: "high" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect([...screen.getByLabelText("Model").options].map((o) => o.textContent)).toEqual(["Opus 5.5", "Haiku 5.5"]);
  });

  it("says that a secret is set, by whom and when, and nothing about its value", async () => {
    show(["Secrets"]);
    const row = (await screen.findByText("DB_PASSWORD")).closest("tr");
    expect(row.textContent).toMatch(/^DB_PASSWORDset2026-12-28 \d\d:\d\d by kariDelete$/);
  });
});

describe("Alerts", () => {
  it("says that failures reach nobody, until an address is saved", async () => {
    saveAlertSettings.mockResolvedValue({
      told: ["slack"], addresses: { slack: "hooks.slack.com", webhook: null }, on_success: true, on_failure: true, on_assertion_failure: true });
    show(["Alerts"]);
    expect(await screen.findByText("No channel. Failures are not sent to anybody.")).toBeInTheDocument();
    const box = screen.getByLabelText("Slack webhook URL");
    fireEvent.change(box, { target: { value: "https://hooks.slack.com/services/T/B/x" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save" }).find((b) => !b.disabled && b.parentElement.contains(box)));
    await waitFor(() => expect(saveAlertSettings).toHaveBeenCalledWith({ slack_webhook_url: "https://hooks.slack.com/services/T/B/x" }));
    expect(await screen.findByText(/a message goes to Slack/)).toBeInTheDocument();
    expect(box).toHaveValue("");
    expect(box.placeholder).toContain("Saved, at hooks.slack.com");
  });

  it("chooses what is sent", async () => {
    saveAlertSettings.mockResolvedValue({ told: [], addresses: {}, on_success: false, on_failure: true, on_assertion_failure: true });
    show(["Alerts"]);
    fireEvent.click(await screen.findByLabelText("A run succeeds"));
    await waitFor(() => expect(saveAlertSettings).toHaveBeenCalledWith({ on_success: false }));
    await waitFor(() => expect(screen.getByLabelText("A run succeeds")).not.toBeChecked());
  });
});
