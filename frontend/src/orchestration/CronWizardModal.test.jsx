import React from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { CronWizardModal } from "./CronWizardModal";

describe("the schedule wizard", () => {
  it("starts a job after another one", () => {
    const save = vi.fn();
    render(<CronWizardModal initial="" jobs={["Load", "Clean up"]} onCancel={() => {}} onSave={save} />);
    fireEvent.click(screen.getByRole("button", { name: "After a job" }));
    expect(screen.getByRole("button", { name: "Use this schedule" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("After"), { target: { value: "Clean up" } });
    expect(screen.getByText("When Clean up has succeeded")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use this schedule" }));
    expect(save).toHaveBeenCalledWith("after Clean up");
  });

  it("lets an interval be used", () => {
    const save = vi.fn();
    render(<CronWizardModal initial="every 2 weeks" jobs={[]} onCancel={() => {}} onSave={save} />);
    fireEvent.click(screen.getByRole("button", { name: "Use this schedule" }));
    expect(save).toHaveBeenCalledWith("every 2 weeks");
  });
});
