import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook } from "@testing-library/react";

const saveFile = vi.fn();
vi.mock("./api", () => ({ api: { saveFile: (...args) => saveFile(...args) } }));

const { useFileActions } = await import("./shell/useFileActions");

beforeEach(() => saveFile.mockReset().mockResolvedValue({}));

async function create(path) {
  const openFile = vi.fn();
  const { result } = renderHook(() => useFileActions({ loadFiles: vi.fn(), addOutput: vi.fn(), openFile }));
  await act(() => result.current.createFile(path));
  expect(openFile).toHaveBeenCalledWith(path);
  return saveFile.mock.calls[0];
}

describe("useFileActions", () => {
  it("makes a new .dpnb file a valid notebook", async () => {
    const [path, content, options] = await create("ingest/load orders.dpnb");
    expect(path).toBe("ingest/load orders.dpnb");
    expect(options).toEqual({ createOnly: true });
    const notebook = JSON.parse(content);
    expect(notebook.title).toBe("load orders");
    expect(notebook.cells.map((c) => c.type)).toEqual(["markdown", "sql"]);
    expect(new Set(notebook.cells.map((c) => c.id)).size).toBe(2);
  });

  it("still leaves other new files empty", async () => {
    expect((await create("notes.txt"))[1]).toBe("");
  });
});
