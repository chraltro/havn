import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { ConnectorSetupWizard } from "./ConnectorSetupWizard";
import { useConnectorSetup } from "./useConnectorSetup";

const SHEET = {
  name: "spreadsheet", display_name: "Spreadsheet", default_schedule: "0 6 * * *",
  params: [{ name: "file", required: true, param_type: "path", description: "The file" }, { name: "sheet", param_type: "string" }],
};

function Both() {
  const setup = useConnectorSetup({ addOutput: vi.fn(), setView: vi.fn(), setHintTrigger: vi.fn(), loadData: vi.fn() });
  return (
    <>
      <button onClick={() => setup.startSetup(SHEET)}>Start</button>
      {setup.selectedType && <ConnectorSetupWizard {...setup} />}
    </>
  );
}

describe("ConnectorSetupWizard", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getScheduler").mockResolvedValue({ timezone: "Europe/Oslo" });
    vi.spyOn(api, "uploadFile").mockResolvedValue({ name: "budget.xlsx", path: "data/budget.xlsx" });
    vi.spyOn(api, "testConnector").mockResolvedValue({ success: true });
    vi.spyOn(api, "discoverConnector").mockResolvedValue([{ name: "budget" }]);
    vi.spyOn(api, "listModels").mockResolvedValue([{ schema: "bronze", name: "budget" }, { schema: "gold", name: "result" }]);
  });

  it("lets you choose a file, and says what the schedule loads and builds before it is saved", async () => {
    const { container } = render(<Both />);
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(screen.getAllByRole("button", { name: "Choose a file" })).toHaveLength(1);
    fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["x"], "budget.xlsx")] } });
    await waitFor(() => expect(screen.getByDisplayValue("data/budget.xlsx")).toBeInTheDocument());

    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Test connection" })); });
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await waitFor(() => expect(container.textContent).toContain("bronze.budget, gold.result."));
    expect(container.textContent).toContain("Every day at 06:00 (0 6 * * *), Europe/Oslo.");
    expect(container.textContent).toContain("It loads landing.budget, then builds the models that read it");
    expect(api.listModels).toHaveBeenCalledWith("source:landing.budget+");
  });
});
