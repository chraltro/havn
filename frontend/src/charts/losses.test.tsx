import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Bars from "./Bars";
import { lossColor } from "./style";

describe("a loss", () => {
  it("has a colour of its own where the numbers are earnings, unless someone has chosen one", () => {
    expect(lossColor({ losses: true }, -5)).toBe("var(--hv-8)");
    expect([lossColor({ losses: true }, 5), lossColor({ losses: true }, null), lossColor({}, -5), lossColor(null, -5)]).toEqual([undefined, undefined, undefined, undefined]);
    expect(lossColor({ losses: true, palette: ["#112233"] }, -5)).toBeUndefined();
  });

  it("is a full bar and not a pale one, and a cost that fell is as it was", () => {
    const rows: [string, number][] = [["Drill", -68], ["Tape", 113]];
    const { container, rerender } = render(<Bars rows={rows} name="Result" locale="en" losses />);
    const bars = () => [...container.querySelectorAll<HTMLElement>(".hv-bar-track > span")].map((b) => b.className);
    expect(bars()).toEqual(["hv-bar-below hv-bar-loss", ""]);
    rerender(<Bars rows={rows} name="Change in costs" locale="en" />);
    expect(bars()).toEqual(["hv-bar-below", ""]);
  });
});
