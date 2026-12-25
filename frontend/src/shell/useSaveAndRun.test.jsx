import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useSaveAndRun } from "./useSaveAndRun";
import { api } from "../api";

vi.mock("../api", () => ({ api: { saveFile: vi.fn() } }));

const noop = () => {};

function setup(over) {
  const props = {
    running: false, addOutput: vi.fn(), runTransformAll: noop, runLint: noop, runCurrentScript: noop,
    runSingleModel: noop, runSelection: noop, runContracts: noop, showConfirm: vi.fn(), setHintTrigger: noop,
    activeFile: "ingest/a.py", activeFileRef: { current: "ingest/a.py" }, fileContent: "x = 1",
    setFileContent: noop, dirty: true, setDirty: vi.fn(), dirtyRef: { current: true },
    fileHashRef: { current: "h1" }, fileContentRef: { current: "x = 1" }, refreshFileHash: noop, ...over,
  };
  return { props, hook: renderHook(() => useSaveAndRun(props)).result };
}

describe("saveFile", () => {
  beforeEach(() => { api.saveFile.mockReset(); });

  it("writes what the editor holds now, also when the last keystrokes have not rendered", async () => {
    api.saveFile.mockResolvedValue({ file_hash: "h2" });
    const { props, hook } = setup({ fileContentRef: { current: "x = 123" } });
    await act(() => hook.current.saveFile());
    expect(api.saveFile).toHaveBeenCalledWith("ingest/a.py", "x = 123", { expectedHash: "h1" });
    expect(props.setDirty).toHaveBeenCalledWith(false);
    expect(props.fileHashRef.current).toBe("h2");
  });

  it("keeps the edits unsaved when overwriting a changed file is refused", async () => {
    api.saveFile.mockRejectedValue(Object.assign(new Error("changed"), { conflict: true }));
    const { props, hook } = setup({ showConfirm: vi.fn().mockResolvedValue(false) });
    let saved;
    await act(async () => { saved = await hook.current.saveFile(); });
    expect(saved).toBe(false);
    expect(api.saveFile).toHaveBeenCalledTimes(1);
    expect(props.setDirty).not.toHaveBeenCalled();
  });
});
