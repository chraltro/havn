import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { clockText } from "./timeAgo";

const setSecret = vi.fn();
const changePassword = vi.fn();
const runStream = vi.fn();
const listUsers = vi.fn();
const getAlertSettings = vi.fn();
const saveAlertSettings = vi.fn();
const createUser = vi.fn(() => Promise.resolve({}));
const getAccessLog = vi.fn();
const updateUser = vi.fn(() => Promise.resolve({}));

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
    changePassword: (...a) => changePassword(...a),
    setSecret: (...args) => setSecret(...args),
    listUsers: () => listUsers(),
    createUser: (...a) => createUser(...a),
    getAccessLog: (...a) => getAccessLog(...a),
    updateUser: (...args) => updateUser(...args),
    getAlertHistory: () => Promise.resolve([]),
    getAlertSettings: () => getAlertSettings(),
    saveAlertSettings: (...args) => saveAlertSettings(...args),
    getLintConfig: () => Promise.resolve({ exists: false }),
    getNightlyBackup: () => Promise.resolve({ supported: false }),
    listBackups: () => Promise.resolve([]),
    getCurrency: () => Promise.resolve({ set: null, used: "NOK" }),
    getDatabaseConfig: () => Promise.resolve({}),
  },
}));
vi.mock("./bi", () => ({ biEndpoint: () => Promise.resolve({ on: false, port: 5433, cert: "", key: "", fixed_by: null, postgres: { enabled: false } }) }));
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
  saveAlertSettings.mockReset();
  getAlertSettings.mockReset().mockResolvedValue({
    told: [], addresses: { slack: null, webhook: null }, on_success: true, on_failure: true, on_assertion_failure: true });
});

function addSecret(key) {
  fireEvent.change(screen.getByLabelText("Secret key"), { target: { value: key } });
  fireEvent.change(screen.getByLabelText("Secret value"), { target: { value: "hunter2" } });
  fireEvent.click(screen.getByRole("button", { name: "Add secret" }));
}

describe("SettingsPanel", () => {
  it("lists everything that starts by itself, with its time zone", async () => {
    render(<SettingsPanel showConfirm={vi.fn()} />);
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
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const nightly = (await screen.findByText("nightly")).closest("tr");
    expect(nightly.textContent).toContain(clockText("2026-03-03T06:00:01Z"));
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

  it("says in red that an editor can read everything, until Python is taken away", async () => {
    listUsers.mockResolvedValue([
      { username: "ada", role: "editor" }, { username: "lise", role: "editor", attributes: { no_python: true } }, { username: "ola", role: "viewer" },
    ]);
    updateUser.mockClear();
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const ada = (await screen.findByLabelText("Role of ada")).closest("td");
    expect(ada.textContent).toContain("can read everything, masked or not");
    expect(screen.getByLabelText("Role of lise").closest("td").textContent).not.toContain("can read everything");
    expect(screen.queryByLabelText("ola cannot run Python")).toBeNull();
    fireEvent.click(screen.getByLabelText("ada cannot run Python"));
    await waitFor(() => expect(updateUser).toHaveBeenCalledWith("ada", { no_python: true }));

    fireEvent.change(screen.getByLabelText("New user role"), { target: { value: "editor" } });
    expect(screen.getAllByRole("status").map((e) => e.textContent).join()).toContain("can read everything");
    fireEvent.click(screen.getByLabelText("The new user cannot run Python"));
    fireEvent.change(screen.getByLabelText("New username"), { target: { value: "bo" } });
    fireEvent.change(screen.getByLabelText("New user password"), { target: { value: "long-enough" } });
    fireEvent.click(screen.getByRole("button", { name: "Add user" }));
    await waitFor(() => expect(createUser).toHaveBeenCalledWith({ username: "bo", password: "long-enough", role: "editor", display_name: undefined, no_python: true, simple_only: false }));
  });

  it("says what a change of role did, and shows it in the access log", async () => {
    listUsers.mockResolvedValue([{ username: "kari", role: "admin" }, { username: "lise", role: "editor", attributes: { simple_only: true } }]);
    getAccessLog.mockResolvedValue([{ id: 1, user: "kari", action: "user_update", resource: "lise", detail: "role=viewer (was editor)", timestamp: "2026-10-01T10:00:00Z" }]);
    render(<SettingsPanel showConfirm={vi.fn()} />);
    expect((await screen.findByLabelText("Role of lise")).closest("td")).toHaveTextContent("Simple view only");
    fireEvent.change(screen.getByLabelText("Role of lise"), { target: { value: "viewer" } });
    expect(await screen.findByText("lise is now a viewer.")).toHaveAttribute("role", "status");
    expect(getAccessLog).not.toHaveBeenCalled();
    const log = screen.getByText("Access log").closest("details");
    log.open = true;
    fireEvent(log, new Event("toggle"));
    expect((await screen.findByText("role=viewer (was editor)")).closest("tr")).toHaveTextContent("kariChanged the userlise");
  });

  it("makes an invitation when no password is given", async () => {
    createUser.mockResolvedValueOnce({ username: "mona", display_name: "Mona Dahl", role: "viewer", password: "abcd-efgh-jkmn-pqrs" });
    render(<SettingsPanel showConfirm={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText("Name of the new user"), { target: { value: "Mona Dahl" } });
    fireEvent.change(screen.getByLabelText("New username"), { target: { value: "mona" } });
    fireEvent.click(screen.getByLabelText("Simple view only"));
    fireEvent.click(screen.getByRole("button", { name: "Add user" }));
    const text = (await screen.findByLabelText("Invitation for mona")).value;
    expect(text).toContain("Hi Mona Dahl.");
    expect(text).toContain("/simple\nUsername: mona\nPassword: abcd-efgh-jkmn-pqrs");
    expect(createUser).toHaveBeenLastCalledWith({ username: "mona", password: undefined, role: "viewer", display_name: "Mona Dahl", no_python: false, simple_only: true });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Invitation for mona")).toBeNull();
  });
});

describe("An invitation", () => {
  it("carries a link to choose a password with, and no password, when the server makes one", async () => {
    createUser.mockResolvedValueOnce({ username: "mona", display_name: "Mona Dahl", role: "viewer", link: { path: "/simple/new-password#key", hours: 24 } });
    render(<SettingsPanel showConfirm={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText("New username"), { target: { value: "mona" } });
    fireEvent.click(screen.getByRole("button", { name: "Add user" }));
    const text = (await screen.findByLabelText("Invitation for mona")).value;
    expect(text).toContain(`${window.location.origin}/simple/new-password#key\nThe link works once, for 24 hours.`);
    expect(text).not.toContain("Password:");
  });
});

describe("The Settings page", () => {
  it("has access first and the colours last, with a menu to both", async () => {
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const menu = screen.getByRole("navigation", { name: "Settings" });
    const names = [...menu.querySelectorAll("button")].map((b) => b.textContent);
    expect(names[0]).toBe("Users");
    expect(names.indexOf("Colors and fonts")).toBeGreaterThan(names.indexOf("Backups"));
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings.indexOf("Users")).toBe(0);
    expect(headings.indexOf("Colors")).toBeGreaterThan(headings.indexOf("Backups"));
    fireEvent.click(screen.getByRole("button", { name: "Backups" }));
    expect(document.activeElement.dataset.section).toBe("backups");
    fireEvent(window, new CustomEvent("havn-subtab", { detail: { tab: "Settings", subTab: "secrets" } }));
    expect(document.activeElement.dataset.section).toBe("secrets");
  });

  it("says that a secret is set, by whom and when, and nothing about its value", async () => {
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const row = (await screen.findByText("DB_PASSWORD")).closest("tr");
    expect(row.textContent).toMatch(/^DB_PASSWORDset2026-12-28 \d\d:\d\d by kariDelete$/);
  });

  it("closes the attributes with Escape and with a cross, and keeps red for what deletes", async () => {
    listUsers.mockResolvedValue([{ username: "ola", role: "viewer", attributes: { region: "north" } }]);
    render(<SettingsPanel showConfirm={vi.fn()} />);
    const open = await screen.findByRole("button", { name: "Edit attributes of ola" });
    fireEvent.click(open);
    expect(screen.getByRole("button", { name: "Add attribute" }).style.color).not.toContain("red");
    fireEvent.keyDown(screen.getByLabelText("Attribute key"), { key: "Escape" });
    expect(screen.queryByLabelText("Attribute key")).toBeNull();
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Close the attributes" }));
    expect(screen.queryByLabelText("Attribute key")).toBeNull();
  });
});

describe("Your password", () => {
  it("is changed with the one you have, and both boxes are emptied", async () => {
    const { default: PasswordSection } = await import("./PasswordSection");
    changePassword.mockReset().mockRejectedValueOnce(new Error("That is not your password")).mockResolvedValue({});
    render(<PasswordSection sec={{}} />);
    const fill = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fill("Your password now", "old one");
    fill("Your new password", "short");
    const save = screen.getByRole("button", { name: "Change password" });
    expect(save.disabled).toBe(true);
    fill("Your new password", "a better password");
    fireEvent.click(save);
    expect((await screen.findByRole("alert")).textContent).toBe("That is not your password");
    fireEvent.click(save);
    expect((await screen.findByRole("status")).textContent).toContain("is changed");
    expect(changePassword).toHaveBeenLastCalledWith("old one", "a better password");
    expect(screen.getByLabelText("Your new password").value).toBe("");
  });
});

describe("Alerts", () => {
  it("says that failures reach nobody, until an address is saved", async () => {
    saveAlertSettings.mockResolvedValue({
      told: ["slack"], addresses: { slack: "hooks.slack.com", webhook: null }, on_success: true, on_failure: true, on_assertion_failure: true });
    render(<SettingsPanel />);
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
    render(<SettingsPanel />);
    fireEvent.click(await screen.findByLabelText("A run succeeds"));
    await waitFor(() => expect(saveAlertSettings).toHaveBeenCalledWith({ on_success: false }));
    await waitFor(() => expect(screen.getByLabelText("A run succeeds")).not.toBeChecked());
  });
});
