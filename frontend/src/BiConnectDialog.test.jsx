import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor, within, cleanup } from "@testing-library/react";
import { LANGUAGE_KEY } from "./simple/language";

const biConnection = vi.fn();
const downloadBiFile = vi.fn();
const copyText = vi.fn();

vi.mock("./bi", async (original) => ({
  ...(await original()),
  biConnection: (...a) => biConnection(...a),
  downloadBiFile: (...a) => downloadBiFile(...a),
}));
vi.mock("./clipboard", () => ({ copyText: (...a) => copyText(...a) }));

const { default: BiConnectDialog } = await import("./BiConnectDialog");
const { default: TablesPanel } = await import("./TablesPanel");

const ready = {
  username: "ada",
  postgres: { enabled: true, host: "numbers.example.com", port: 5433, database: "havn", encrypted: true, tls: "required", local_only: false },
  odata: { url: "https://numbers.example.com/odata/" },
};
const tables = [
  { schema: "_havn", name: "users" },
  { schema: "landing", name: "invoice" },
  { schema: "gold", name: "margin" },
  { schema: "gold", name: "outstanding" },
];

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  biConnection.mockResolvedValue(ready);
  downloadBiFile.mockResolvedValue(undefined);
  copyText.mockResolvedValue(true);
});
afterEach(cleanup);

describe("BiConnectDialog", () => {
  it("opens with the table it was opened from chosen for Tableau", async () => {
    render(<BiConnectDialog table="gold.outstanding" tables={tables} onClose={() => {}} />);
    const select = await screen.findByLabelText("Table");
    expect(select).toHaveValue("gold.outstanding");
    // havn's own tables are not offered, and the finished models stand first.
    expect(within(select).getAllByRole("option").map((o) => o.value)).toEqual(["gold.margin", "gold.outstanding", "landing.invoice"]);
    expect(screen.getByText("The file opens Power BI Desktop on this warehouse. Pick gold.outstanding in its navigator.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open in Tableau" }));
    await waitFor(() => expect(downloadBiFile).toHaveBeenCalledWith("/bi/tableau.tds?schema=gold&table=outstanding", "gold.outstanding.tds"));
  });

  it("opens Power BI live unless a copy of the data is asked for", async () => {
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open in Power BI" }));
    await waitFor(() => expect(downloadBiFile).toHaveBeenLastCalledWith("/bi/powerbi.pbids?mode=DirectQuery", "havn.pbids"));
    fireEvent.change(screen.getByLabelText("Mode"), { target: { value: "Import" } });
    fireEvent.click(screen.getByRole("button", { name: "Open in Power BI" }));
    await waitFor(() => expect(downloadBiFile).toHaveBeenLastCalledWith("/bi/powerbi.pbids?mode=Import", "havn.pbids"));
  });

  it("gives the Excel address and the connection details, each with a copy button", async () => {
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    expect(await screen.findByLabelText("OData address")).toHaveValue("https://numbers.example.com/odata/");
    fireEvent.click(screen.getByRole("button", { name: "Copy address" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument());
    expect(copyText.mock.calls[0][0]).toBe("https://numbers.example.com/odata/");
    fireEvent.click(screen.getByRole("button", { name: "Copy the server" }));
    await waitFor(() => expect(copyText).toHaveBeenLastCalledWith("numbers.example.com", expect.anything()));
    for (const what of ["port", "database", "username"]) expect(screen.getByRole("button", { name: `Copy the ${what}` })).toBeInTheDocument();
    expect(screen.getByText("ada")).toBeInTheDocument();
  });

  it("says how to turn the endpoint on when it is off, and keeps Excel", async () => {
    biConnection.mockResolvedValue({ ...ready, postgres: { enabled: false } });
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    expect(await screen.findByRole("note")).toHaveTextContent("An administrator turns them on in Settings. Excel already works.");
    expect(screen.queryByRole("button", { name: "Open in Power BI" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Open in Tableau" })).toBeNull();
    expect(screen.queryByText("Any PostgreSQL client")).toBeNull();
    expect(screen.getByRole("button", { name: "Copy address" })).toBeInTheDocument();
  });

  it("says when only this machine can connect, and when the connection is not encrypted", async () => {
    biConnection.mockResolvedValue({ ...ready, postgres: { ...ready.postgres, encrypted: false, local_only: true } });
    const first = render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    expect(await screen.findByRole("note")).toHaveTextContent("Only programs on the machine havn runs on can connect.");
    first.unmount();
    biConnection.mockResolvedValue({ ...ready, postgres: { ...ready.postgres, encrypted: false, tls: "off" } });
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    expect(await screen.findByRole("note")).toHaveTextContent("The PostgreSQL endpoint is not encrypted.");
  });

  it("shows why a file did not come, and why the details did not load, with a way to try again", async () => {
    downloadBiFile.mockRejectedValue(new Error("No table gold.margin"));
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open in Tableau" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No table gold.margin");
    cleanup();
    biConnection.mockRejectedValueOnce(new Error("Server error (500)"));
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server error (500)");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Open in Power BI" })).toBeInTheDocument();
  });

  it("closes on its close button and on Escape, and is a labelled dialog", async () => {
    const onClose = vi.fn();
    render(<BiConnectDialog tables={tables} onClose={onClose} />);
    const dialog = await screen.findByRole("dialog", { name: "Connect a BI tool" });
    fireEvent.keyDown(dialog, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("reads in Norwegian for someone who chose it in the simple view", async () => {
    localStorage.setItem(LANGUAGE_KEY, "nb");
    biConnection.mockResolvedValue({ ...ready, postgres: { enabled: false } });
    render(<BiConnectDialog tables={tables} onClose={() => {}} />);
    expect(await screen.findByRole("dialog", { name: "Koble til et BI-verktøy" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("En administrator slår dem på under Innstillinger (Settings) i ingeniørvisningen. Excel virker allerede.");
    expect(screen.getByRole("button", { name: "Kopier adressen" })).toBeInTheDocument();
  });
});

describe("the Tables page", () => {
  it("offers to connect a BI tool from the list of tables", async () => {
    render(<TablesPanel selectedTable={null} tables={tables} onSelectTable={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Connect a BI tool" }));
    expect(await screen.findByRole("dialog", { name: "Connect a BI tool" })).toBeInTheDocument();
    expect(await screen.findByLabelText("Table")).toHaveValue("gold.margin");
  });
});
