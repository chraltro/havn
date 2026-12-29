import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const api = vi.hoisted(() => ({ saveAlertSettings: vi.fn(), saveMailServer: vi.fn(), testMail: vi.fn(), testAlert: vi.fn(), testHeartbeat: vi.fn() }));
vi.mock("./api", () => ({ api }));
import { EmailAlerts, MailServer, NotStarted, Watcher } from "./AlertWays";

const mail = { host: "", port: 587, encryption: "starttls", username: "", from_address: "", password_saved: false };
const settings = { told: [], addresses: {}, mail, mail_ready: false, email_to: [], not_started_minutes: 15, heartbeat: { minutes: 5, internal: false } };
const onSaved = vi.fn();
const onTold = vi.fn();
const show = (Part, more = {}) => render(<Part sec={{}} settings={{ ...settings, ...more }} maySave onSaved={onSaved} onTold={onTold} />);
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => { vi.clearAllMocks(); for (const f of Object.values(api)) f.mockResolvedValue({ ...settings }); });

describe("the ways an alert goes", () => {
  it("saves the addresses, and says that no mail server is set up", async () => {
    show(EmailAlerts);
    type("E-mail", "kari@example.com, ola@example.com");
    expect(screen.getByRole("note").textContent).toContain("No mail server is set up");
    fireEvent.click(screen.getByText("Save addresses"));
    await waitFor(() => expect(api.saveAlertSettings).toHaveBeenCalledWith({ email_to: ["kari@example.com", "ola@example.com"] }));
  });

  it("saves the mail server, and the password only when one is typed", async () => {
    api.saveMailServer.mockResolvedValue({ ...settings, mail: { ...mail, host: "smtp.example.com", password_saved: true } });
    show(MailServer);
    type("Server", "smtp.example.com");
    type("Sent from", "havn@example.com");
    type("Encryption", "tls");
    fireEvent.click(screen.getByText("Save mail server"));
    await waitFor(() => expect(api.saveMailServer).toHaveBeenCalledWith(
      { host: "smtp.example.com", port: 465, encryption: "tls", username: "", from_address: "havn@example.com" }));
    type("Password", "word");
    fireEvent.click(screen.getByText("Save mail server"));
    await waitFor(() => expect(api.saveMailServer.mock.calls[1][0].password).toBe("word"));
    await waitFor(() => expect(screen.getByLabelText("Password").value).toBe(""));
  });

  it("sends a test through a saved server, and tells what went wrong", async () => {
    api.testMail.mockRejectedValue(new Error("Nothing answers at smtp.example.com, port 25"));
    show(MailServer, { mail: { ...mail, host: "smtp.example.com" } });
    type("Send a test to", "kari@example.com");
    fireEvent.click(screen.getByText("Send test"));
    await waitFor(() => expect(onTold).toHaveBeenCalledWith({ success: false, message: "Nothing answers at smtp.example.com, port 25" }));
  });

  it("sets how long a run may be late, also when it was set in the file", async () => {
    show(NotStarted, { not_started_minutes: 45 });
    expect(screen.getByRole("combobox").value).toBe("45");
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "0" } });
    await waitFor(() => expect(api.saveAlertSettings).toHaveBeenCalledWith({ not_started_minutes: 0 }));
  });

  it("shows why the watcher got no call", () => {
    show(Watcher, { addresses: { heartbeat: "hc-ping.com" }, heartbeat: { minutes: 5, internal: false, problem: "the scheduler has stopped" } });
    expect(screen.getByText(/not made: the scheduler has stopped/)).toBeTruthy();
  });
});
