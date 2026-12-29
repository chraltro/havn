import { expect, it } from "vitest";
import cases from "../test/numbers.json";
import { dateWriter } from "./columns";
import { axisText, valueText } from "./format";
import { shareText } from "./plot";
import { formatNumber } from "./style";
import type { Locale } from "../simple/types";

type Case = [string, Locale, number, ...(string | number | null)[]];

// tests/test_report_charts.py holds the charts of a report to the same list.
it("writes every number as a report does", () => {
  const plain = (text: string) => text.replace(/\u202f/g, "\u00a0");
  const wrong = (cases as unknown as Case[]).filter(([kind, locale, v, ...rest]) => {
    const said =
      kind === "value"
        ? valueText(locale, v)
        : kind === "axis"
          ? axisText(locale, v, rest[0] as number)
          : kind === "scale"
            ? axisText(locale, v, rest[0] as number, false, rest[1] as number)
          : kind === "share"
            ? shareText(locale, v, [v, rest[0] as number])
          : kind === "whole"
            ? axisText(locale, v, rest[0] as number, true)
          : kind === "units"
            ? formatNumber(v, rest[0] as string, rest[1] as number | null, null, locale, rest[2] as string)
          : kind === "date"
            ? dateWriter(locale, rest[0] as string)!(v)!
          : formatNumber(v, rest[0] as string, rest[1] as number | null, rest[2] as string, locale);
    return plain(said) !== rest[rest.length - 1];
  });
  expect(wrong).toEqual([]);
});

it("does not put a minus before nothing", () => {
  expect(formatNumber(-0.004, "plain", 0, null, "en")).toBe("0");
  expect(formatNumber(-0.004, "currency", null, "USD", "en")).toBe("$0.00");
});

it("gives an amount no currency when nobody has said which", () => {
  expect(formatNumber(1250, "currency")).toBe("1,250");
  expect(formatNumber(1250, "currency", null, "NOK")).toMatch(/^NOK\s1,250$/);
});
