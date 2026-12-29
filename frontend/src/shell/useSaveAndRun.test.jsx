import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useSaveAndRun } from "./useSaveAndRun";
import { api } from "../api";

vi.mock("../api", () => ({ api: { saveFile: vi.fn(), readFile: vi.fn() } }));

const noop = () => {};

function setup(over) {
  const props = {
    running: false, addOutput: vi.fn(), runTransformAll: noop, runLint: noop, runCurrentScript: noop,
    runSingleModel: noop, runSelection: noop, runContracts: noop, askConflict: vi.fn(), setHintTrigger: noop,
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

  describe("when the file changed on disk", () => {
    const conflict = () => Object.assign(new Error("changed"), { conflict: true });
    beforeEach(() => { api.readFile.mockReset().mockResolvedValue({ content: "x = 9", file_hash: "h9", language: "python" }); });

    it("shows both versions, and keeps the edits unsaved when nothing is chosen", async () => {
      api.saveFile.mockRejectedValue(conflict());
      const { props, hook } = setup({ askConflict: vi.fn().mockResolvedValue("keep") });
      let saved;
      await act(async () => { saved = await hook.current.saveFile(); });
      expect(saved).toBe(false);
      expect(props.askConflict).toHaveBeenCalledWith(expect.objectContaining({ disk: "x = 9", mine: "x = 1" }));
      expect(api.saveFile).toHaveBeenCalledTimes(1);
      expect(props.setDirty).not.toHaveBeenCalled();
    });

    it("writes only over the version that was shown", async () => {
      api.saveFile.mockRejectedValueOnce(conflict()).mockResolvedValue({ file_hash: "h10" });
      const { hook } = setup({ askConflict: vi.fn().mockResolvedValue("overwrite") });
      await act(() => hook.current.saveFile());
      expect(api.saveFile).toHaveBeenLastCalledWith("ingest/a.py", "x = 1", { expectedHash: "h9" });
    });

    it("takes the file on disk when that is chosen, and saves nothing", async () => {
      api.saveFile.mockRejectedValue(conflict());
      const { props, hook } = setup({ askConflict: vi.fn().mockResolvedValue("load"), setFileContent: vi.fn() });
      await act(() => hook.current.saveFile());
      expect(props.setFileContent).toHaveBeenCalledWith("x = 9");
      expect(props.fileHashRef.current).toBe("h9");
      expect(props.setDirty).toHaveBeenCalledWith(false);
      expect(api.saveFile).toHaveBeenCalledTimes(1);
    });
  });
});
