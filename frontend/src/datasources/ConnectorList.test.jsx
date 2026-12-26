import { describe, it, expect } from "vitest";
import React from "react";
import { render, screen } from "@testing-library/react";
import { ActiveConnectors } from "./ConnectorList";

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
