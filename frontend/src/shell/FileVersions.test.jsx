import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

vi.mock("./FileCompare", () => ({ default: ({ disk, mine }) => <div data-testid="compare">{disk} / {mine}</div> }));
vi.mock("../api", () => ({ api: { listFileVersions: vi.fn(), readFileVersion: vi.fn() } }));

import { api } from "../api";
import FileVersions from "./FileVersions";

const at = "2026-10-01T10:00:00+00:00";
const versions = [
  { id: "a1", at, by: "jonas", how: "saved", withheld: false, current: true },
  { id: "b2", at, by: "jonas", how: "saved", withheld: true, current: false },
  { id: "c3", at, by: null, how: "outside", withheld: false, current: false },
  { id: "d4", at, by: "Kari", how: "commit", message: "Margin", withheld: false, current: false },
];

beforeEach(() => {
  api.listFileVersions.mockResolvedValue({ versions });
  api.readFileVersion.mockImplementation((_, id) => Promise.resolve({ content: `text of ${id}` }));
});

const open = (props) => render(
  <FileVersions path="transform/gold/m.sql" mine="now" language="sql" canWrite onPutBack={vi.fn()} onClose={vi.fn()} {...props} />);

describe("FileVersions", () => {
  it("opens on the newest earlier version and puts the chosen one back", async () => {
    const onPutBack = vi.fn();
    open({ onPutBack });
    expect((await screen.findByTestId("compare")).textContent).toBe("text of c3 / now");
    fireEvent.click(screen.getByRole("option", { name: /Kari\. Commit: Margin/ }));
    await screen.findByText("text of d4 / now");
    fireEvent.click(screen.getByRole("button", { name: "Put this back" }));
    expect(onPutBack.mock.calls[0][0]).toBe("text of d4");
  });

  it("says why a version cannot be opened", async () => {
    open();
    expect((await screen.findByRole("option", { name: /Held a password, not kept/ })).disabled).toBe(true);
  });

  it("has no way to put back for somebody who only reads", async () => {
    open({ canWrite: false });
    await screen.findByTestId("compare");
    expect(screen.queryByRole("button", { name: "Put this back" })).toBeNull();
  });

  it("says so when there is nothing earlier", async () => {
    api.listFileVersions.mockResolvedValue({ versions: [] });
    open();
    await screen.findByText(/There is no earlier version yet/);
  });
});
