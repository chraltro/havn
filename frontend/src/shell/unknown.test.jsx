import { afterEach, describe, expect, it, vi } from "vitest";
import React from "react";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { api } from "../api";
import FileTree from "../FileTree";
import MaskingPanel from "../MaskingPanel";
import TablesPanel from "../TablesPanel";
import { SchemaTree } from "./SchemaTree";

vi.mock("../AuthContext", () => ({ useCan: () => () => true, useAuth: () => ({ currentUser: { role: "admin" } }) }));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("an empty list says there is nothing only when the server has said so", () => {
  it("holds for files and tables, while they are read and after that failed", () => {
    const none = /No files found|No tables yet/;
    for (const about of [{ waiting: true }, { failed: true, loadFailed: true, loadError: "locked" }]) {
      render(<><FileTree files={[]} onSelect={() => {}} filter="" {...about} /><SchemaTree tables={[]} filter="" {...about} /><TablesPanel tables={[]} {...about} /></>);
      expect(screen.queryByText(none)).toBeNull();
      cleanup();
    }
    render(<><FileTree files={[]} onSelect={() => {}} filter="" /><SchemaTree tables={[]} filter="" /><TablesPanel tables={[]} /></>);
    expect(screen.getAllByText(none)).toHaveLength(3);
  });

  it("holds for masking policies", async () => {
    vi.spyOn(api, "getMaskingMethods").mockResolvedValue([]);
    vi.spyOn(api, "listTables").mockResolvedValue([]);
    const list = vi.spyOn(api, "listMaskingPolicies").mockRejectedValue(new Error("The warehouse is locked"));
    render(<MaskingPanel />);
    await waitFor(() => expect(screen.getByText(/could not be read/)).toBeTruthy());
    expect(screen.queryByText("No masking policies configured")).toBeNull();
    list.mockResolvedValue([]);
    screen.getByText("Try again").click();
    await waitFor(() => expect(screen.getByText("No masking policies configured")).toBeTruthy());
  });
});
