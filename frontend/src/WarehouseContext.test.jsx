import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";

const listFiles = vi.fn();
vi.mock("./api", () => ({ api: {
  listFiles: () => listFiles(), listTables: () => Promise.resolve([]), listStreams: () => Promise.resolve({}),
} }));
const { WarehouseProvider, useWarehouse, FILES_EVERY_MS } = await import("./WarehouseContext");

let drawn = 0;
function Names() {
  drawn += 1;
  return <p>{useWarehouse().files.map((f) => f.path).join(" ") || "none"}</p>;
}
const file = (path) => ({ name: path, path, type: "file" });

describe("files made outside the browser", () => {
  beforeEach(() => { vi.useFakeTimers(); listFiles.mockReset(); });
  afterEach(() => vi.useRealTimers());

  it("show up by themselves, and when one comes back to the window", async () => {
    listFiles.mockImplementation(async () => [file("a.sql")]);
    render(<WarehouseProvider enabled><Names /></WarehouseProvider>);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByText("a.sql")).toBeInTheDocument();

    const before = drawn;
    await act(() => vi.advanceTimersByTimeAsync(FILES_EVERY_MS * 3));
    expect(drawn).toBe(before);

    listFiles.mockImplementation(async () => [file("a.sql"), file("b.sql")]);
    await act(() => vi.advanceTimersByTimeAsync(FILES_EVERY_MS));
    expect(screen.getByText("a.sql b.sql")).toBeInTheDocument();

    listFiles.mockImplementation(async () => [file("c.sql")]);
    await act(async () => { window.dispatchEvent(new Event("focus")); await vi.advanceTimersByTimeAsync(1); });
    expect(screen.getByText("c.sql")).toBeInTheDocument();
  });
});
