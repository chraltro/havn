import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, renderHook, act, waitFor } from "@testing-library/react";
import { useEditorBuffer } from "./useEditorBuffer";
import { useOpenFile } from "./useOpenFile";
import { useSaveAndRun } from "./useSaveAndRun";
import { FileTabs } from "./FileTabs";
import { api } from "../api";

vi.mock("../api", () => ({ api: { readFile: vi.fn(), saveFile: vi.fn() } }));

const noop = () => {};
let disk;

function setup(showConfirm = vi.fn()) {
  const addOutput = vi.fn();
  const view = renderHook(() => {
    const buffer = useEditorBuffer();
    const shared = { ...buffer, addOutput, askConflict: noop, activeTab: "Editor" };
    const open = useOpenFile({ ...shared, files: [], loadFiles: noop, showConfirm, setActiveTab: noop, setPreview: noop, setPreviewError: noop });
    const save = useSaveAndRun({ ...shared, setHintTrigger: noop });
    const type = (text) => { buffer.fileContentRef.current = text; buffer.dirtyRef.current = true; buffer.setFileContent(text); buffer.setDirty(true); };
    return { ...buffer, ...open, ...save, type };
  });
  const now = () => view.result.current;
  return { now, showConfirm, addOutput, does: (fn) => act(async () => { await fn(now()); }), ...view };
}

beforeEach(() => {
  sessionStorage.clear();
  disk = { "a.sql": "A", "b.sql": "B", "c.sql": "C" };
  api.readFile.mockReset().mockImplementation(async (path) => {
    if (!(path in disk)) throw Object.assign(new Error("not found"), { status: 404 });
    return { content: disk[path], file_hash: `hash ${disk[path]}`, language: "sql" };
  });
  api.saveFile.mockReset();
});

describe("several open files", () => {
  it("keeps unsaved text in the file that is left, without a question", async () => {
    const h = setup();
    await h.does((e) => e.openFile("a.sql"));
    await h.does((e) => e.type("A edited"));
    await h.does((e) => e.openFile("b.sql"));
    expect(h.now().fileContent).toBe("B");
    expect(h.now().dirty).toBe(false);
    expect(h.now().tabs.paths).toEqual(["a.sql", "b.sql"]);
    expect(h.now().tabs.isDirty("a.sql")).toBe(true);
    await h.does((e) => e.openFile("a.sql"));
    expect([h.now().fileContent, h.now().dirty, h.now().fileHashRef.current]).toEqual(["A edited", true, "hash A"]);
    expect(h.showConfirm).not.toHaveBeenCalled();
  });

  it("reads a file without unsaved text from disk again, and warns when one with it has changed", async () => {
    const h = setup();
    await h.does((e) => e.openFile("a.sql"));
    await h.does((e) => e.type("A edited"));
    await h.does((e) => e.openFile("b.sql"));
    disk["a.sql"] = "A by another";
    await h.does((e) => e.openFile("a.sql"));
    await waitFor(() => expect(h.addOutput).toHaveBeenCalledWith("warn", expect.stringContaining("a.sql changed on disk")));
    expect(h.now().fileContent).toBe("A edited");
    expect(h.now().fileHashRef.current).toBe("hash A");
    disk["b.sql"] = "B by another";
    await h.does((e) => e.openFile("b.sql"));
    expect(h.now().fileContent).toBe("B by another");
  });

  it("knows that a file is saved when the save ends after it was left", async () => {
    let done;
    api.saveFile.mockReturnValue(new Promise((resolve) => { done = resolve; }));
    const h = setup();
    await h.does((e) => e.openFile("a.sql"));
    await h.does((e) => e.type("A edited"));
    let saving;
    act(() => { saving = h.now().saveFile(); });
    await h.does((e) => e.openFile("b.sql"));
    disk["a.sql"] = "A edited";
    await act(async () => { done({ file_hash: "hash A edited" }); await saving; });
    expect(h.now().tabs.isDirty("a.sql")).toBe(false);
    expect(h.now().fileContent).toBe("B");
  });

  it("asks before it closes a file with unsaved text, and then shows the next one", async () => {
    const h = setup(vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true));
    for (const path of ["a.sql", "b.sql", "c.sql"]) await h.does((e) => e.openFile(path));
    await h.does((e) => e.openFile("b.sql"));
    await h.does((e) => e.type("B edited"));
    await h.does((e) => e.closeFile("b.sql"));
    expect(h.now().fileContent).toBe("B edited");
    await h.does((e) => e.closeFile("b.sql"));
    expect([h.now().activeFile, h.now().fileContent, h.now().dirty]).toEqual(["c.sql", "C", false]);
    expect(h.now().tabs.paths).toEqual(["a.sql", "c.sql"]);
    await h.does((e) => e.openFile("b.sql"));
    expect(h.now().fileContent).toBe("B");
  });

  it("closes the others, but not one with unsaved text", async () => {
    const h = setup();
    await h.does((e) => e.openFile("a.sql"));
    await h.does((e) => e.type("A edited"));
    await h.does((e) => e.openFile("b.sql"));
    await h.does((e) => e.openFile("c.sql"));
    await h.does((e) => e.closeOthers());
    expect(h.now().tabs.paths).toEqual(["a.sql", "c.sql"]);
  });

  it("asks before the page is left with unsaved text in any of them", async () => {
    const h = setup();
    await h.does((e) => e.openFile("a.sql"));
    await h.does((e) => e.type("A edited"));
    await h.does((e) => e.openFile("b.sql"));
    const leaving = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(leaving);
    expect(leaving.defaultPrevented).toBe(true);
  });

  it("forgets a file that is gone", async () => {
    const h = setup();
    await h.does((e) => e.openFile("a.sql"));
    await h.does((e) => e.openFile("b.sql"));
    delete disk["a.sql"];
    await h.does((e) => e.openFile("a.sql"));
    expect(h.now().activeFile).toBe("b.sql");
    expect(h.now().tabs.paths).toEqual(["b.sql"]);
  });
});

describe("FileTabs", () => {
  const show = (paths, over = {}) => render(<FileTabs paths={paths} activeFile={paths[0]} isDirty={() => false} {...over} />);

  it("is not there for one file", () => {
    const { container } = show(["transform/gold/a.sql"]);
    expect(container.innerHTML).toBe("");
  });

  it("names the folder when two files have the same name", () => {
    const onClose = vi.fn();
    show(["transform/gold/a.sql", "transform/silver/a.sql", "ingest/b.py"], { onClose });
    expect(screen.getByRole("button", { name: "gold/a.sql" }).getAttribute("aria-current")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Close silver/a.sql" }));
    expect(onClose).toHaveBeenCalledWith("transform/silver/a.sql");
    expect(screen.getByRole("button", { name: "b.py" })).toBeTruthy();
  });
});
