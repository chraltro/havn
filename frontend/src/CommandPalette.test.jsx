import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const names = {
  listDashboards: vi.fn(() => Promise.resolve([{ id: "d1", name: "Management report 2026" }])),
  listAnswers: vi.fn(() => Promise.reject(new Error("off"))),
  getQueryHistory: vi.fn(() => Promise.resolve({ saved: [{ name: "Late invoices", sql: "SELECT 1" }] })),
  listReports: vi.fn(() => Promise.resolve([{ id: "r1", name: "Monday mail" }])),
  listJobs: vi.fn(() => Promise.resolve([{ id: "j1", name: "hr-nightly" }])),
};
vi.mock("./api", () => ({ api: names }));
vi.mock("./parts", () => ({
  together: { listUsers: () => Promise.resolve([{ username: "ola", display_name: "Ola Berg", role: "viewer" }]) },
}));

const { default: CommandPalette } = await import("./CommandPalette");

// jsdom does not implement scrollIntoView, which the palette uses to keep the
// selected result visible.
Element.prototype.scrollIntoView ||= () => {};

function palette(props = {}) {
  return (
    <CommandPalette isOpen onClose={() => {}} files={[]} tables={[]} streams={{}}
      onOpenFile={() => {}} onNavigate={() => {}} onRunStream={() => {}} {...props} />
  );
}

describe("CommandPalette", () => {
  beforeEach(() => localStorage.clear());

  it("puts the caret in the search field when it opens, even if focus is elsewhere", async () => {
    // Opening it while the code editor had focus left the palette open with
    // typing still going into the editor. Simulate something holding focus.
    const other = document.createElement("textarea");
    document.body.appendChild(other);
    other.focus();

    render(palette());
    const input = screen.getByLabelText("Command palette search");
    await waitFor(() => expect(document.activeElement).toBe(input));
    other.remove();
  });

  it("is a modal dialog whose search box points at the highlighted result", () => {
    render(palette());
    const dialog = screen.getByRole("dialog", { name: "Command palette" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");

    const input = screen.getByRole("combobox", { name: "Command palette search" });
    const listbox = screen.getByRole("listbox");
    expect(input.getAttribute("aria-controls")).toBe(listbox.id);

    const options = screen.getAllByRole("option");
    expect(options.length).toBeGreaterThan(1);
    expect(input.getAttribute("aria-activedescendant")).toBe(options[0].id);
    expect(options[0].getAttribute("aria-selected")).toBe("true");

    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(input.getAttribute("aria-activedescendant")).toBe(options[1].id);
    expect(options[1].getAttribute("aria-selected")).toBe("true");
    expect(options[0].getAttribute("aria-selected")).toBe("false");
  });

  it("keeps Tab inside the palette instead of moving to the page behind it", async () => {
    const user = userEvent.setup();
    render(
      <>
        <button type="button">behind the palette</button>
        {palette()}
      </>,
    );
    const input = screen.getByRole("combobox", { name: "Command palette search" });
    input.focus();
    await user.tab();
    expect(document.activeElement).toBe(input);
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(input);
  });

  it("closes once on Escape", () => {
    const onClose = vi.fn();
    render(palette({ onClose }));
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Command palette search" }), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("says so when nothing matches, without an empty listbox", () => {
    render(palette());
    const input = screen.getByRole("combobox", { name: "Command palette search" });
    fireEvent.change(input, { target: { value: "zzzzqqqq" } });
    expect(screen.getByRole("status").textContent).toBe("No results");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(input.getAttribute("aria-expanded")).toBe("false");
    expect(input.hasAttribute("aria-activedescendant")).toBe(false);
  });

  it("opens the file that was typed, though another one was used last", () => {
    localStorage.setItem("havn_palette_mru", JSON.stringify(["file:transform/silver/hr_employee_month.sql"]));
    const onOpenFile = vi.fn();
    const files = ["transform/bronze/hr_employee.sql", "transform/silver/hr_employee_month.sql", "ingest/hr_employees.py"]
      .map((path) => ({ type: "file", path }));
    render(palette({ files, onOpenFile }));
    const input = screen.getByRole("combobox", { name: "Command palette search" });
    fireEvent.change(input, { target: { value: "hr_employee.sql" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onOpenFile).toHaveBeenCalledWith("transform/bronze/hr_employee.sql");
  });

  it("opens the table that was picked, not only the page of tables", () => {
    const onSelectTable = vi.fn();
    render(palette({ tables: [{ schema: "gold", name: "sales", type: "BASE TABLE" }], onSelectTable }));
    const input = screen.getByRole("combobox", { name: "Command palette search" });
    fireEvent.change(input, { target: { value: "sales" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSelectTable).toHaveBeenCalledWith("gold", "sales");
  });

  it("finds anything that has a name, also when one list cannot be read", async () => {
    const onNavigate = vi.fn();
    render(palette({ onNavigate }));
    const input = screen.getByLabelText("Command palette search");
    const first = async (text) => {
      fireEvent.change(input, { target: { value: text } });
      return waitFor(() => screen.getAllByRole("option")[0]);
    };
    expect((await first("management")).textContent).toContain("Management report 2026");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(window.location.pathname).toBe("/data/dashboards/d1");
    for (const [text, name, goes] of [["monday", "Monday mail", "Reports:open:r1"], ["hr-night", "hr-nightly", "Orchestration"],
      ["ola berg", "Ola Berg", "Settings:users"], ["slack", "Alerts", "Settings:alerts"], ["restore", "Rewind", "DAG:Rewind"], ["late inv", "Late invoices", "Query"]]) {
      expect((await first(text)).textContent).toContain(name);
      fireEvent.keyDown(input, { key: "Enter" });
      expect(onNavigate).toHaveBeenLastCalledWith(goes);
    }
    expect(window.__havn_prefill_query.sql).toBe("SELECT 1");
    delete window.__havn_prefill_query;
    window.history.replaceState(null, "", "/");
  });

  it("dims the page behind and does nothing else to it", () => {
    render(palette());
    expect(screen.getByRole("dialog").style.backdropFilter || "").toBe("");
  });
});
