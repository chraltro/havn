import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen } from "@testing-library/react";

vi.mock("../api", () => ({ api: { getStarts: () => Promise.resolve({ scheduler_runs: true, starts: [] }) } }));

const { ActiveConnectors, ConnectorList } = await import("./ConnectorList");

const CONNECTOR = { name: "tripletex", type: "tripletex", has_script: true, script_path: "ingest/connector_tripletex.py" };

describe("ActiveConnectors", () => {
  it("finds a connector's last run under the path of its script", () => {
    const health = { "ingest/connector_tripletex.py": { status: "success", started_at: new Date().toISOString() } };
    render(<ActiveConnectors configured={[CONNECTOR]} health={health} syncing={null} doSync={() => {}} setView={() => {}} />);
    expect(screen.getByText(/^synced /)).toBeTruthy();
    expect(screen.queryByText("not yet synced")).toBeNull();
  });

  it("says so when a connector has not run", () => {
    render(<ActiveConnectors configured={[CONNECTOR]} health={{}} syncing={null} doSync={() => {}} setView={() => {}} />);
    expect(screen.getByText("not yet synced")).toBeTruthy();
  });
});

describe("ConnectorList", () => {
  it("points out a script that gets no corrections, and only that one", () => {
    const list = (own_copy) => <ConnectorList configured={[{ ...CONNECTOR, own_copy }]} health={{}} syncing={null} />;
    const { rerender } = render(list(true));
    expect(screen.getByText(/gets no corrections from havn/)).toBeTruthy();
    rerender(list(false));
    expect(screen.queryByText(/gets no corrections/)).toBeNull();
  });
});
