import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { PlanJobsTab } from "./PlanJobsTab";

const NIGHT = {
  name: "night", targets: ["gold.a"], resolve: "none", schedules: ["0 6 * * *"], tags: [], enabled: true, retry: null, notify: [], told: [],
  timezone: null, runs_in: "Europe/Oslo", next_run: "2026-06-02T04:00:00Z",
};
const settings = (told, addresses = {}) => ({ told, addresses: { slack: null, webhook: null, ...addresses }, on_failure: true });

describe("PlanJobsTab", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "listJobs").mockResolvedValue([NIGHT]);
    vi.spyOn(api, "getScheduler").mockResolvedValue({ timezone: "Europe/Oslo" });
    vi.spyOn(api, "getAlertSettings").mockResolvedValue(settings([]));
    vi.spyOn(api, "getOrchestrationDag").mockResolvedValue({ nodes: [{ id: "gold.a" }], edges: [] });
    vi.spyOn(api, "planJob").mockResolvedValue({
      steps: [{ step: 1, target: "bronze.a" }, { step: 2, target: "gold.a" }], ingest_count: 0, transform_count: 2, export_count: 0, problems: [],
    });
  });

  it("says that nobody is told, and shows the schedule on the clock it follows", async () => {
    render(<PlanJobsTab onSwitchToResults={vi.fn()} showConfirm={vi.fn()} />);
    expect(await screen.findByText(/Failures are not sent to anybody/)).toBeInTheDocument();
    expect(screen.getByText("Every day at 06:00, Europe/Oslo")).toBeInTheDocument();
    expect(screen.getByText(/2 Jun, 06:00/)).toBeInTheDocument();
  });

  it("has the streams in the same list, to run and to open where they are written", async () => {
    api.listJobs.mockResolvedValue([NIGHT, {
      kind: "stream", name: "sync-pay", targets: ["ingest: pay"], schedules: ["30 5 * * *"], tags: [], enabled: true, runs_in: "Europe/Oslo",
    }]);
    const run = vi.spyOn(api, "runStream").mockResolvedValue({});
    const open = vi.fn();
    render(<PlanJobsTab onSwitchToResults={vi.fn()} onOpenFile={open} showConfirm={vi.fn()} />);
    expect(await screen.findByText("1 job and 1 stream")).toBeInTheDocument();
    expect(screen.getByText("Every day at 05:30, Europe/Oslo")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "project.yml" }));
    expect(open).toHaveBeenCalledWith("project.yml");
    expect(screen.queryByRole("button", { name: "Delete job sync-pay" })).toBe(null);
    fireEvent.click(screen.getAllByRole("button", { name: "Run" })[1]);
    await waitFor(() => expect(run).toHaveBeenCalledWith("sync-pay"));
  });

  it("starts a job after another one, chosen where the schedules are", async () => {
    const create = vi.spyOn(api, "createJob").mockResolvedValue({});
    render(<PlanJobsTab onSwitchToResults={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "+ New job" }));
    fireEvent.change(screen.getByPlaceholderText("daily-refresh"), { target: { value: "mine" } });
    fireEvent.change(screen.getByLabelText("Add a target"), { target: { value: "gold.a" } });
    fireEvent.blur(screen.getByLabelText("Add a target"));
    fireEvent.change(screen.getByLabelText("Start after another job"), { target: { value: "night" } });
    expect(screen.getByText("When night has succeeded")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Create" }).at(-1));
    await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({ schedules: ["after night"] })));
  });

  it("says nothing when somebody is told, or when the job is meant to be silent", async () => {
    api.listJobs.mockResolvedValue([{ ...NIGHT, told: ["slack"] }, { ...NIGHT, name: "quiet", notify: ["none"] }]);
    render(<PlanJobsTab onSwitchToResults={vi.fn()} showConfirm={vi.fn()} />);
    expect(await screen.findByText("quiet")).toBeInTheDocument();
    expect(screen.queryByText(/Failures are not sent/)).toBe(null);
  });

  it("takes targets that are typed, shows what they run, and saves the time zone, the channel and no retries", async () => {
    api.getAlertSettings.mockResolvedValue(settings(["slack", "webhook"], { slack: "hooks.slack.com", webhook: "x.no" }));
    const create = vi.spyOn(api, "createJob").mockResolvedValue({});
    render(<PlanJobsTab onSwitchToResults={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "+ New job" }));
    fireEvent.change(screen.getByPlaceholderText("daily-refresh"), { target: { value: "mine" } });
    const box = screen.getByLabelText("Add a target");
    fireEvent.change(box, { target: { value: "+gold.a bronze.b" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(box).toHaveValue("");
    expect(await screen.findByText("Runs 2 models")).toBeInTheDocument();
    expect(api.planJob).toHaveBeenLastCalledWith({ targets: ["+gold.a", "bronze.b"], resolve: "none" });

    fireEvent.change(screen.getByLabelText("Time zone"), { target: { value: "America/New_York" } });
    const tell = screen.getByLabelText("Tell when it fails");
    expect([...tell.options].map((o) => o.text)).toEqual([
      "As in Settings: Slack and the webhook", "Only Slack", "Only the webhook", "Only the server's log", "Nobody"]);
    fireEvent.change(tell, { target: { value: "webhook" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Create" }).at(-1));
    await waitFor(() => expect(create).toHaveBeenCalled());
    expect(create.mock.calls[0][0]).toMatchObject({
      targets: ["+gold.a", "bronze.b"], timezone: "America/New_York", notify: ["webhook"], retry: null });
  });

  it("names the field that is wrong in a schedule, the same way in both places", async () => {
    const create = vi.spyOn(api, "createJob");
    render(<PlanJobsTab onSwitchToResults={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "+ New job" }));
    fireEvent.change(screen.getByPlaceholderText("daily-refresh"), { target: { value: "mine" } });
    fireEvent.change(screen.getByLabelText("Add a target"), { target: { value: "gold.a" } });
    fireEvent.blur(screen.getByLabelText("Add a target"));
    fireEvent.click(screen.getByRole("button", { name: "+ Add schedule" }));
    fireEvent.change(screen.getByPlaceholderText("0 6 * * *"), { target: { value: "61 6 * * *" } });
    expect(screen.getAllByText(/Minute: 61 is outside 0-59/)).toHaveLength(1);
    fireEvent.click(screen.getAllByRole("button", { name: "Create" }).at(-1));
    expect(screen.getAllByText(/Minute: 61 is outside 0-59/)).toHaveLength(2);
    expect(create).not.toHaveBeenCalled();
  });
});
