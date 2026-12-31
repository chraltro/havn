import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import SeeThrough from "../looks/SeeThrough";
import ValueColors from "../looks/ValueColors";
import Chart from "./Chart";
import { byValue } from "./byValue";
import type { ChartType } from "./types";

const [GREEN, YELLOW, RED] = ["#00ff00", "#ffff00", "#ff0000"];
const colors = [GREEN, YELLOW, RED];
const ROWS = [["Molde", 100], ["Oslo", 3], ["Hamar", 2], ["Bergen", 1]] as [string, number][];

describe("colours that follow the number", () => {
  // The same numbers as in tests/test_look.py, where a report works them out.
  it("has the lowest, the middle and the highest number where the colours are", () => {
    const { color, marks } = byValue({ valueColors: { colors } }, [1, 2, 3, 100, null])!;
    expect([1, 2.5, 100].map(color)).toEqual(colors);
    expect(marks.map((m) => m.at)).toEqual([1, 2.5, 100]);
    expect(color(1.75)).toBe(`color-mix(in srgb, ${GREEN} 50%, ${YELLOW})`);
  });

  it("has zero in the middle where there are numbers on both sides of it, and one colour for numbers that are alike", () => {
    expect(byValue({ valueColors: { colors } }, [-10, 5])!.color(0)).toBe(YELLOW);
    expect(byValue({ valueColors: { colors } }, [4, 4])!.color(4)).toBe(YELLOW);
    expect(byValue({}, [1, 2])).toBeNull();
  });

  it("changes where somebody has said", () => {
    const { color, marks } = byValue({ valueColors: { colors, limits: [10, 50] } }, [1, 10, 49, 50])!;
    expect([1, 10, 49, 50].map(color)).toEqual([GREEN, YELLOW, YELLOW, RED]);
    expect(marks.map((m) => [m.at, m.from])).toEqual([[10, false], [10, true], [50, true]]);
  });

  it.each(["bar", "hbar", "pie", "donut", "treemap", "funnel"] as ChartType[])("is how a %s is drawn", (type) => {
    const { container } = render(<Chart type={type} columns={["City", "Sales"]} rows={ROWS} config={{ valueColors: { colors } }} name="Sales" locale="en" height={300} />);
    const html = container.innerHTML.replace(/rgb\(255, 0, 0\)/g, RED).replace(/rgb\(0, 255, 0\)/g, GREEN);
    expect(html).toContain(RED);
    expect(html).toContain(GREEN);
  });

  it("leaves a name the colour it was given", () => {
    const { container } = render(<Chart type="bar" columns={["City", "Sales"]} rows={ROWS} config={{ valueColors: { colors }, seriesColors: { Molde: "#123456" } }} name="Sales" locale="en" height={300} />);
    expect(container.innerHTML).toContain("#123456");
    expect(container.innerHTML).not.toContain(`--hv-c: ${RED}`);
  });
});

describe("choosing them", () => {
  it("has traffic lights ready, and takes limits when there is one for each", () => {
    const say = vi.fn();
    const { rerender } = render(<ValueColors value={null} locale="en" onChange={say} look={{}} />);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "up" } });
    const up = say.mock.lastCall![0];
    expect(up.colors).toHaveLength(3);
    expect(up.limits).toBeNull();
    rerender(<ValueColors value={up} locale="en" onChange={say} look={{}} />);
    const [first, second] = screen.getAllByRole("textbox");
    fireEvent.change(first, { target: { value: "1 000 000" } });
    expect(screen.getByText(/a limit for each colour/)).toBeInTheDocument();
    fireEvent.change(second, { target: { value: "5,000,000.5" } });
    fireEvent.blur(second);
    expect(say.mock.lastCall![0]).toEqual({ colors: up.colors, limits: [1000000, 5000000.5] });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "" } });
    expect(say.mock.lastCall![0]).toBeNull();
  });
});

describe("circles one sees through", () => {
  it("are filled as chosen on a map, and the choice is settled when it is let go", () => {
    const say = vi.fn();
    const { container } = render(<SeeThrough locale="en" value={55} onChange={say} />);
    const slide = container.querySelector("input")!;
    fireEvent.change(slide, { target: { value: "90" } });
    expect(say).not.toHaveBeenCalled();
    fireEvent.pointerUp(slide);
    expect(say).toHaveBeenCalledWith(90);
  });
});
