import { describe, expect, it } from "vitest";
import { dateAndTime, dateOnly, duration, short, size, sizeParts, whole } from "./units";

describe("a length of time", () => {
  it.each([
    [0, "0 ms"],
    [38, "38 ms"],
    [999.4, "999 ms"],
    [999.6, "1.0 s"],
    [2400, "2.4 s"],
    [59900, "59.9 s"],
    [59960, "1m 0s"],
    [108000, "1m 48s"],
    [3599600, "1h 0m"],
    [7500000, "2h 5m"],
    [-5200, "-5.2 s"],
  ])("%s ms is %s", (ms, said) => expect(duration(ms)).toBe(said));

  it("says a dash, or what it is told, when nothing was measured", () => {
    expect(duration(null)).toBe("–");
    expect(duration(undefined, "")).toBe("");
  });
});

describe("a size", () => {
  it.each([
    [0, "0 B"],
    [2048, "2.0 KB"],
    [1932735283, "1.8 GB"],
    [53687091200, "50 GB"],
  ])("%s bytes is %s", (bytes, said) => expect(size(bytes)).toBe(said));

  it("comes in two parts for where the unit is drawn smaller", () => {
    expect(sizeParts(1932735283)).toEqual({ value: "1.8", unit: "GB" });
  });

  it("says what it is told when nothing was measured", () => expect(size(null, "none")).toBe("none"));
});

describe("a count", () => {
  it.each([
    [950, "950"],
    [1200, "1.2K"],
    [41200000, "41.2M"],
    [3.25, "3.3"],
    [-4100, "-4.1K"],
  ])("%s is shortened to %s", (n, said) => expect(short(n)).toBe(said));

  it("is written in full with every digit", () => {
    expect(whole(1234567).replace(/\D/g, "")).toBe("1234567");
    expect(whole(null)).toBe("–");
  });
});

describe("a time from the server", () => {
  it("keeps what is no time as it is", () => {
    expect(dateAndTime("not a time")).toBe("not a time");
    expect(dateOnly(null, "never")).toBe("never");
  });

  it("can leave the year out", () => {
    const at = "2026-12-28T12:00:00";
    expect(dateAndTime(at)).toContain("2026");
    expect(dateAndTime(at, "", { year: false })).not.toContain("2026");
  });
});
