import { describe, it, expect } from "vitest";
import { rankName } from "./searchRank";

const best = (q, names) => names.map((n) => [n, rankName(q, n)]).filter(([, r]) => r >= 0).sort((a, b) => a[1] - b[1])[0]?.[0];

describe("rankName", () => {
  const names = ["hr_employee_month.sql", "hr_employees.py", "hr_employee.sql", "the_hr_employee.sql"];

  it("puts the exact name first, with or without its ending", () => {
    expect(best("hr_employee.sql", names)).toBe("hr_employee.sql");
    expect(best("hr_employee", names)).toBe("hr_employee.sql");
    expect(best("HR_EMPLOYEE", ["silver.hr_employee_month", "bronze.hr_employee"])).toBe("bronze.hr_employee");
  });

  it("goes from the beginning of a name, to any part of it, to letters in order", () => {
    expect(best("hr_emp", ["my_hr_emp.sql", "hr_employee.sql"])).toBe("hr_employee.sql");
    expect(best("month", ["my_on_the.sql", "hr_employee_month.sql"])).toBe("hr_employee_month.sql");
    expect(rankName("hem", "hr_employee_month.sql")).toBeGreaterThan(100);
    expect(rankName("xyz", "hr_employee.sql")).toBe(-1);
  });
});
