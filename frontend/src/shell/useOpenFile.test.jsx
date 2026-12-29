import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useOpenFile } from "./useOpenFile";
import { notifyFilesChanged } from "../filesChanged";
import { api } from "../api";

vi.mock("../api", () => ({ api: { readFile: vi.fn() } }));

function setup(over) {
  const props = {
    files: [], loadFiles: vi.fn(), addOutput: vi.fn(), showConfirm: vi.fn(), setActiveTab: vi.fn(),
    activeFile: "transform/a.sql", setActiveFile: vi.fn(), activeFileRef: { current: "transform/a.sql" },
    setFileContent: vi.fn(), setFileLang: vi.fn(), dirty: false, setDirty: vi.fn(), dirtyRef: { current: false },
    fileHashRef: { current: "old" }, setPreview: vi.fn(), setPreviewError: vi.fn(), fileContentRef: { current: "bad" },
    activeTab: "Git", askConflict: vi.fn(), ...over,
  };
  const hook = renderHook((p) => useOpenFile(p), { initialProps: props });
  return { props, hook };
}

describe("the open file changed on disk", () => {
  beforeEach(() => { api.readFile.mockReset().mockResolvedValue({ content: "good", file_hash: "new" }); });

  it("is read again when something says that files changed", async () => {
    const { props } = setup();
    await act(async () => { notifyFilesChanged(["transform/a.sql"]); });
    expect(props.setFileContent).toHaveBeenCalledWith("good");
    expect(props.fileHashRef.current).toBe("new");
  });

  it("is read again on the way back to the editor", async () => {
    const { props, hook } = setup();
    await act(async () => { hook.rerender({ ...props, activeTab: "Editor" }); });
    expect(props.setFileContent).toHaveBeenCalledWith("good");
  });

  it("does not take unsaved changes away", async () => {
    const { props } = setup({ dirtyRef: { current: true } });
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    expect(props.setFileContent).not.toHaveBeenCalled();
    expect(props.fileHashRef.current).toBe("old"); // so the next save is refused, and shows both
    expect(props.addOutput).toHaveBeenCalledWith("warn", expect.stringContaining("changed on disk"));
  });

  it("shows both when the agent edited a file with unsaved changes", async () => {
    const { props, hook } = setup({ dirtyRef: { current: true }, askConflict: vi.fn().mockResolvedValue("load") });
    await act(() => hook.result.current.reloadActiveFile());
    expect(props.askConflict).toHaveBeenCalledWith(expect.objectContaining({ disk: "good", mine: "bad" }));
    expect(props.setFileContent).toHaveBeenCalledWith("good");
  });
});
