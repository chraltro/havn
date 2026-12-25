import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const listAvailableConnectors = vi.fn();
const listConfiguredConnectors = vi.fn();
const getConnectorHealth = vi.fn();

vi.mock("../api", () => ({
  api: {
    listAvailableConnectors: (...a) => listAvailableConnectors(...a),
    listConfiguredConnectors: (...a) => listConfiguredConnectors(...a),
    getConnectorHealth: (...a) => getConnectorHealth(...a),
    getCDCStatus: () => Promise.resolve([]),
  },
}));

const { default: DataSourcesPanel } = await import("./DataSourcesPanel");

beforeEach(() => {
  listAvailableConnectors.mockReset().mockResolvedValue([]);
  listConfiguredConnectors.mockReset().mockResolvedValue([]);
  getConnectorHealth.mockReset().mockResolvedValue([]);
});

describe("DataSourcesPanel load errors", () => {
  it("says the connectors could not be loaded instead of showing a fresh install", async () => {
    listConfiguredConnectors.mockRejectedValueOnce(new Error("server returned 500"));
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load connectors: server returned 500");
    expect(screen.queryByRole("button", { name: /^Manage/ })).toBeNull();
  });

  it("loads the list again on Retry", async () => {
    listConfiguredConnectors.mockRejectedValueOnce(new Error("down"));
    listConfiguredConnectors.mockResolvedValue([{ name: "pg", type: "postgres", has_script: true, params: {} }]);
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Manage (1)" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps the connector list when only the health request fails", async () => {
    listConfiguredConnectors.mockResolvedValue([{ name: "pg", type: "postgres", has_script: true, params: {} }]);
    getConnectorHealth.mockRejectedValue(new Error("health down"));
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load connector health: health down");
    expect(screen.getByText("pg")).toBeInTheDocument();
  });
});
