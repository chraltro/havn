import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import Bars from "./Bars";
import Chart from "./Chart";
import { along, analyzeColumns } from "./columns";

describe("groups with a number to be sorted by", () => {
  const read = (values: (string | null)[], rest?: string) => along("en", analyzeColumns(["g"], values.map((v) => [v]))[0], values.map((v) => [v]), {}, "None", rest);
  const ages = ["1 Not yet due", "2 1–30 days", "3 31–60 days"];

  it("stand without the number, and are clicked by their whole name", () => {
    const a = read([...ages.slice(0, 2), null, ages[2]]);
    expect(a.full).toEqual(["Not yet due", "1–30 days", "None", "31–60 days"]);
    expect(a.raw[1]).toBe("2 1–30 days");
    expect(read([...ages, "Other"], "Other").full[3]).toBe("Other");
  });

  it("keep a number that is not one to sort by", () => {
    for (const names of [["1 day", "2 days", "3 days"], ["3 Sales", "4 Goods", "5 Pay"], ["10 North", "20 South", "30 West"], ["1 A", "2 B"], ["1 A", "2 B", "C"]]) {
      expect(read(names).full).toEqual(names);
    }
  });

  it("keep the colour that was given to the whole name", () => {
    const rows = ages.map((g, i) => [g, i + 1]);
    const drawn = render(<Chart type="pie" columns={["g", "n"]} rows={rows} config={{ seriesColors: { "2 1–30 days": "#123456" } }} />).container;
    expect(drawn.innerHTML).toContain("#123456");
    expect(drawn.textContent).not.toContain("2 1–30");
    const pick = vi.fn();
    const bars = render(<Bars name="Unpaid" locale="en" rows={rows as [string, number][]} colors={{ "2 1–30 days": "#123456" }} onPick={pick} />).container;
    expect((bars.querySelectorAll(".hv-bar-track > span")[1] as HTMLElement).style.background).toMatch(/#123456|18, 52, 86/);
    screen.getByRole("button", { name: "1–30 days" }).click();
    expect(pick).toHaveBeenCalledWith("2 1–30 days");
  });
});
