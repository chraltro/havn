import { screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { show } from "../test/helpers";
import { ScheduleText } from "./ReportSchedule";

const job = { id: "p1", title: "Møterapport", period_kind: "month" as const, scheduler_runs: true };

test.each([
  // The hour is the job's own: 6 in Oslo is 5 in London, and midnight in Oslo is the day before in London.
  [{ day: 10, hour: 6, next_run_at: "2027-01-10T05:00:00+00:00" }, "Den 10. hver måned kl. 06.00. Neste gang 10. jan. 2027."],
  [{ day: 1, hour: 0, next_run_at: "2027-01-31T23:00:00+00:00" }, "Den 1. hver måned kl. 00.00. Neste gang 1. feb. 2027."],
  [{ day: 28, hour: 21, next_run_at: "2027-03-01T02:00:00+00:00" }, "Den 28. hver måned kl. 21.00. Neste gang 28. feb. 2027."],
])("the next run is on the day the job says", (at, text) => {
  show(<p>{<ScheduleText schedule={{ ...job, ...at }} />}</p>);
  expect(screen.getByRole("paragraph")).toHaveTextContent(text);
});
