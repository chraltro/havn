import { describe, expect, it } from "vitest";
import { describeCron, isValidSchedule, nextRunsForSchedule, scheduleProblem } from "./cron";

describe("schedules", () => {
  it.each([
    ["61 6 * * *", "Minute: 61 is outside 0-59"],
    ["0 6 * * MAN", 'Day of week: "MAN" is not a number'],
    ["0 6 32 * *", "Day of month: 32 is outside 1-31"],
    ["0 18-6 * * *", "Hour: 18-6 goes backwards"],
    ["*/0 6 * * *", 'Minute: "*/0" has no whole number after the /'],
    ["every other day", "every 30 minutes"],
  ])("names what is wrong with %s", (expr, said) => {
    expect(isValidSchedule(expr)).toBe(false);
    expect(scheduleProblem(expr)).toContain(said);
  });

  it("says how many fields there are when there are not five", () => {
    expect(scheduleProblem("0 6 * *")).toContain("has 5 fields");
    expect(scheduleProblem("0 6 * *")).toContain("this has 4");
  });

  it.each(["0 6 * * MON-FRI", "0 6 * jan 7", "@daily", "5/15 * * * *", "every 2 weeks", "after Load"])(
    "takes %s, as the server does", (expr) => {
      expect(isValidSchedule(expr)).toBe(true);
      expect(scheduleProblem(expr)).toBe(null);
    },
  );

  it.each([
    ["0 6 * * *", "Every day at 06:00"], ["@daily", "Every day at 00:00"], ["30 17 * * 1-5", "Every weekday at 17:30"],
    ["0 6 * * MON-FRI", "Every weekday at 06:00"], ["0 9 * * 1-3", "Every Mon, Tue, Wed at 09:00"], ["0 9 * * 7", "Every Sunday at 09:00"],
    ["0 9 * * 6,0", "Every weekend at 09:00"],
  ])("reads %s as %s", (expr, words) => expect(describeCron(expr)).toBe(words));

  it("lets */2 days and a weekday both hold, as the server does", () => {
    for (const at of nextRunsForSchedule("0 6 */2 * 1", 3)) {
      expect(at.getDay()).toBe(1);
      expect(at.getDate() % 2).toBe(1);
    }
  });
});
