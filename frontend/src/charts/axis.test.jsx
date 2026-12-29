import { describe, expect, it, vi } from "vitest";
import React, { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import Chart from "./Chart";
import { numbers, ticksOf, unitSize } from "./style";
import { niceScale } from "./scale";
import UnitNumber from "../UnitNumber";

const rows = [["2026-01-01", 1000000, 500000], ["2026-02-01", 1500000, 250000]];
const axis = (container) => [...container.querySelectorAll("svg text")].map((t) => t.textContent);
const draw = (config, type = "stacked") => render(<Chart type={type} columns={["month", "A", "B"]} rows={rows} config={config} print={600} height={300} />).container;

describe("the value axis", () => {
  it("knows what one on it stands for", () => {
    expect([{}, { displayUnits: "millions" }, { amounts: "thousand" }, { numberFormat: "#,##0," }, { numberFormat: "0.0,," }, { numberFormat: "0%" }, { numberFormat: "percent" }].map(unitSize)).toEqual([1, 1e6, 1e3, 1e3, 1e6, 0.01, 0.01]);
  });

  it("never has the same label twice", () => {
    const config = { numberFormat: "#,##0," };
    const said = ticksOf("en", config, numbers("en", config), niceScale(0, 2000)).filter(Boolean);
    expect(said).toEqual(["0", "1", "2"]);
  });

  it("has a format, a logarithmic scale and an angle of its own", () => {
    expect(axis(draw({ axisFormat: "0.00,," }))).toContain("1.50");
    expect(axis(draw({ logScale: true }, "line"))).not.toContain("0");
    expect(draw({ labelAngle: "upright" }).querySelector("[transform*='rotate(-90)']")).toBeTruthy();
  });

  it("has the total on top of each stack", () => {
    expect(axis(draw({ stackTotals: true })).slice(-2)).toEqual(["1.5M", "1.75M"]);
    expect(axis(draw({}))).not.toContain("1.75M");
  });

  it("takes a number as it is read on the axis", () => {
    const saved = vi.fn();
    const Field = () => {
      const [value, set] = useState(1500000);
      return <UnitNumber aria-label="max" config={{ displayUnits: "thousands" }} value={value} onChange={(v) => (set(v), saved(v))} />;
    };
    render(<Field />);
    const field = screen.getByLabelText("max");
    expect(field).toHaveValue(1500);
    fireEvent.change(field, { target: { value: "2000" } });
    expect(saved).toHaveBeenLastCalledWith(2000000);
    fireEvent.change(field, { target: { value: "" } });
    expect(saved).toHaveBeenLastCalledWith(undefined);
  });
});
