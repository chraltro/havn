import { renderHook, act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { useConnectorSetup } from "./useConnectorSetup";

const CSV = { name: "csv", display_name: "CSV", params: [] };
const taken = () => Object.assign(new Error("There is already a connection named 'csv_1'"), { status: 409 });
const done = { connection_name: "csv_1", tables: ["t"], script_path: "ingest/connector_csv_1.py" };

function start(more = {}) {
  const props = {
    addOutput: vi.fn(), setView: vi.fn(), setHintTrigger: vi.fn(), loadData: vi.fn(), showConfirm: vi.fn(), ...more,
  };
  const { result } = renderHook(() => useConnectorSetup(props));
  act(() => result.current.startSetup(CSV));
  return { props, result };
}

describe("useConnectorSetup", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("suggests a name no connection has", () => {
    const { result } = start({ configured: [{ name: "csv_1" }, { name: "csv_2" }] });
    expect(result.current.connectionName).toBe("csv_3");
  });

  it("asks before it replaces a connection, and leaves it alone on no", async () => {
    const setup = vi.spyOn(api, "setupConnector").mockRejectedValue(taken());
    const { props, result } = start({ showConfirm: vi.fn().mockResolvedValue(false) });
    await act(() => result.current.doSetup());
    expect(props.showConfirm).toHaveBeenCalledOnce();
    expect(setup).toHaveBeenCalledOnce();
    expect(props.setView).not.toHaveBeenCalledWith("home");
  });

  it("replaces it on yes", async () => {
    const setup = vi.spyOn(api, "setupConnector").mockRejectedValueOnce(taken()).mockResolvedValueOnce(done);
    const { props, result } = start({ showConfirm: vi.fn().mockResolvedValue(true) });
    await act(() => result.current.doSetup());
    expect(setup.mock.calls.map((c) => c.at(-1))).toEqual([false, true]);
    expect(props.setView).toHaveBeenLastCalledWith("home");
  });

  it("sends an emptied schedule as none, so the connector's own does not come back", async () => {
    const setup = vi.spyOn(api, "setupConnector").mockResolvedValue(done);
    const { result } = start();
    act(() => result.current.startSetup({ ...CSV, default_schedule: "0 6 * * *" }));
    expect(result.current.schedule).toBe("0 6 * * *");
    act(() => result.current.setSchedule(""));
    await act(() => result.current.doSetup());
    expect(setup.mock.calls[0][5]).toBe("");
  });
});
