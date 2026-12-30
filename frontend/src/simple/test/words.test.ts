import { describe, expect, it } from "vitest";
import { covered, amount, cell, decimals, figure, figures, measured, period, when } from "../format";
import { columnLabel, STRINGS, tr } from "../strings";
import { partsSaid, type Tile } from "../dashboards";
import { checksLine, headlineSentence, openedWith, trustLine } from "../summary";
import type { Headline } from "../types";
import { fixtures } from "./helpers";

const plain = (s: string) => s.replace(/[\u00a0\u202f]/g, " ");

describe("strings", () => {
  const entries = Object.entries(STRINGS) as [string, { nb: string; en: string }][];

  it("has both languages for every key, with the same placeholders", () => {
    const holes = (s: string) => (s.match(/\{\w+/g) ?? []).sort().join();
    for (const [key, { nb, en }] of entries) {
      expect(nb?.trim(), key).toBeTruthy();
      expect(en?.trim(), key).toBeTruthy();
      expect(holes(nb), key).toBe(holes(en));
    }
  });

  it("keeps the copy rules", () => {
    for (const [key, { nb, en }] of entries) {
      expect(`${nb} ${en}`, key).not.toMatch(/!|—|\bAI\b|\bKI\b|assist|Get started|Learn more|Submit|Oops/i);
    }
  });
});

describe("format", () => {
  it("writes numbers the way each language does", () => {
    expect(plain(amount("nb", 1230111.78, "DECIMAL(38,2)"))).toBe("1 230 111,78");
    expect(amount("en", 1230111.78, "DECIMAL(38,2)")).toBe("1,230,111.78");
    expect(amount("nb", 7.3, "DOUBLE")).toBe("7,3");
    expect(amount("nb", 7, "DOUBLE")).toBe("7");
    expect(plain(figure("nb", 1230111.78))).toBe("1 230 112");
    expect(figure("nb", 12.345)).toBe("12,35");
  });

  it("reads a period without letting a time zone move it", () => {
    expect(period("nb", "2026-11-01 00:00:00", "month")).toBe("november 2026");
    expect(period("en", "2026-10-01", "quarter")).toBe("Q4 2026");
    expect(period("nb", "2026-01-01", "year")).toBe("2026");
  });

  it("writes cells by type, and leaves identifiers unspaced", () => {
    expect(cell("nb", "2026-11-01 00:00:00", { name: "month", type: "TIMESTAMP" })).toBe("november 2026");
    expect(cell("nb", "2026-11-03", { name: "invoice_date", type: "DATE" })).toBe("3. nov. 2026");
    expect(cell("nb", 11439, { name: "invoice_number", type: "INTEGER" })).toBe("11439");
    expect(cell("nb", false, { name: "is_credit_note", type: "BOOLEAN" })).toBe("Nei");
    expect(cell("nb", null, { name: "x" })).toBe("");
  });

  it("says near times in words", () => {
    const now = new Date(2026, 11, 21, 15, 0);
    expect(when("nb", new Date(2026, 11, 21, 6, 5).toISOString(), now)).toBe("i dag kl. 06.05");
    expect(when("en", new Date(2026, 11, 20, 23, 59).toISOString(), now)).toBe("yesterday at 23:59");
    expect(when("nb", null)).toBe("aldri");
  });

  it("names a column it does not know by its own words", () => {
    expect(columnLabel("nb", "customer_name")).toBe("Kunde");
    expect(columnLabel("nb", "amount")).toBe("Beløp");
    expect(columnLabel("nb", "average_amount")).toBe("Average amount");
    expect(columnLabel("nb", "average_amount", "Snittbeløp")).toBe("Snittbeløp");
  });

  it("writes what a figure counts after it", () => {
    expect(plain(measured("nb", 84.5, "%"))).toBe("84,5 %");
    expect(measured("en", 84.5, "%")).toBe("84.5%");
    expect(plain(measured("nb", 31, "dager"))).toBe("31 dager");
    expect(measured("nb", 31, null)).toBe("31");
  });
});

describe("numbers in one column", () => {
  it("have the same decimals, whatever noise a float carries", () => {
    expect(decimals([100, 100.00000000000001, null], "DOUBLE")).toBe(0);
    expect(cell("nb", 100.00000000000001, { name: "share", type: "DOUBLE" })).toBe("100");
    expect(decimals([100, 61.68], "DOUBLE")).toBe(2);
    expect(cell("nb", 100, { name: "share", type: "DOUBLE" }, 2)).toBe("100,00");
    expect(plain(measured("nb", 99.99999999999999, "%"))).toBe("100 %");
    const write = figures("nb", [100, 88.13]);
    expect([write(100), write(88.13)]).toEqual(["100,00", "88,13"]);
  });
});

describe("one of something", () => {
  it("is not written in the plural", () => {
    expect(tr("nb", "sources.rows", { tables: 1, rows: "1" })).toBe("1 tabell, 1 rad");
    expect(tr("en", "sources.rows", { tables: 2, rows: "1,055" })).toBe("2 tables, 1,055 rows");
    expect(tr("nb", "count.customer_name", { count: "1" })).toBe("1 kunde.");
  });
});

describe("the lines under a figure", () => {
  const { headline, preview, checks } = fixtures.home.answers[0];

  it("states the headline's own facts", () => {
    expect(plain(headlineSentence("nb", headline, preview.columns))).toBe(
      "17 kunder. Størst er Aasen Landskap AS med 293 334.",
    );
    expect(plain(headlineSentence("nb", { ...headline, unit: "kr" }, preview.columns))).toContain("med 293 334 kr.");
    // With a second number in the table the rows are still customers.
    expect(plain(headlineSentence("nb", headline, [...preview.columns, "days_overdue"]))).toMatch(/^17 kunder\./);
    const bare = { ...headline, top: null, previous: null, count: null };
    expect(headlineSentence("nb", bare, preview.columns)).toBe("");
  });

  it("tells of the answer's second number in the same period", () => {
    const month = { ...headline, top: null, count: null, also: [{ label: "Dekningsgrad i prosent", value: 40.4, previous: 35 }] };
    expect(plain(headlineSentence("nb", month, []))).toBe(
      "Dekningsgrad i prosent: 40,40, mot 35,00 i oktober 2026.",
    );
    expect(plain(headlineSentence("en", { ...month, also: [{ ...month.also[0], label: "Margin", previous: null }] }, []))).toMatch(/Margin: 40\.40?\.$/);
  });

  it("says what happened in the period asked about, and that the question took something else for granted", () => {
    const margin = {
      ...headline, unit: "%", grain: "month", top: null, count: null,
      comparison: {
        name: "driftsmarginen", period: "2026-10-01", previous_period: "2026-09-01", value: 84.54, previous: 79.61,
        change: 4.93, assumed: "down" as const, holds: false as boolean | null, missing: false, parts: [],
      },
    };
    const says = (c: Partial<typeof margin.comparison>, locale: "nb" | "en" = "nb") =>
      plain(headlineSentence(locale, { ...margin, comparison: { ...margin.comparison, ...c } as any }, []));
    expect(says({})).toBe("Driftsmarginen falt ikke i oktober 2026. Tallet steg fra 79,6 % i september 2026 til 84,5 %.");
    expect(says({ name: "the operating margin" }, "en")).toBe(
      "The operating margin did not fall in October 2026. It rose from 79.6% in September 2026 to 84.5%.",
    );
    expect(says({ change: 0, value: 79.61 })).toBe(
      "Driftsmarginen falt ikke i oktober 2026. Tallet var 79,6 % i september 2026 også.",
    );
    expect(says({ assumed: "up", holds: true })).toBe(
      "Driftsmarginen steg fra 79,6 % i september 2026 til 84,5 % i oktober 2026.",
    );
    expect(says({ assumed: null, holds: null, change: -4.93, value: 79.61, previous: 84.54 })).toContain("Driftsmarginen falt fra 84,5 %");
    expect(says({ missing: true, value: null })).toContain("har ikke tall for både september 2026 og oktober 2026");
  });

  it("says which part of a year that is not over was compared", () => {
    const result = {
      ...headline, unit: "kr", grain: "year", top: null, count: null,
      comparison: {
        name: "driftsresultatet", period: "2026-01-01", previous_period: "2025-01-01", value: 198518, previous: 1095035,
        change: -896517, assumed: null, holds: null, missing: false, parts: [],
        spans: { period: ["2026-01-01", "2026-12-01"], previous_period: ["2025-01-01", "2025-12-01"] },
      },
    };
    const says = (c: object, locale: "nb" | "en" = "nb") =>
      plain(headlineSentence(locale, { ...result, comparison: { ...result.comparison, ...c } } as any, []));
    expect(says({})).toBe(
      "Ned fra 1 095 035 kr i perioden januar til november 2025.",
    );
    expect(says({ assumed: "up", holds: false })).toMatch(/^Driftsresultatet steg ikke i januar til november 2026\. Ned fra/);
    expect(says({ uneven: true, spans: null, previous: null, change: null })).toBe(
      "Dataene dekker ikke like mye av 2025 og 2026, så de kan ikke sammenlignes.",
    );
    expect(covered("nb", "2026-10-01", "quarter", ["2026-10-01", "2026-12-01"])).toBe("oktober og november 2026");
    expect(covered("en", "2026-10-01", "quarter", ["2026-10-01", "2026-11-01"])).toBe("October 2026");
    const alone = { ...result, comparison: null, previous: 1095035, previous_period: "2025-01-01", previous_span: ["2025-01-01", "2025-12-01"] };
    expect(plain(headlineSentence("en", alone as any, []))).toContain("January to November 2025 showed");
  });

  it("names every part that was checked against a source", () => {
    const parts = ["Omsetning i regnskapet", "Varekost i nettbutikken"].map((label, i) => ({ id: `control_${i}`, label, status: "pass" }));
    const all = [...parts, { id: "parts", label: "Delene gir tallet", status: "pass" }] as any;
    expect(checksLine("nb", all, "ok", false).text).toBe("Stemmer med: Omsetning i regnskapet, Varekost i nettbutikken.");
  });

  it("names the check against the source, and puts bad news first", () => {
    expect(checksLine("nb", checks, "ok", false)).toEqual({
      tone: "pass",
      text: "Stemmer med: Salgsinntekter i hovedboken (konto 3000 til 3999).",
    });
    const failed = [...checks, { id: "x", label: "Totalen", status: "fail", detail: "Avviker med 10,00" }];
    expect(checksLine("nb", failed, "failed", false)).toEqual({ tone: "fail", text: "Totalen: Avviker med 10,00." });
    // The number was built again since: the amounts are of the one before it.
    expect(checksLine("nb", failed, "stale", false)).toEqual({ tone: "warn", text: "Stemte ikke før siste oppdatering, og er ikke kontrollert etterpå." });
    // Whoever may not read why is not told the opposite of what was found.
    const unsaid = { id: "sources", label: "Every source is checked", status: "warn" } as any;
    expect(checksLine("en", [...checks, unsaid], "ok", false).text).toBe("Every source is checked: not all of it.");
    // A second number without a control of its own does not hide that the first one agrees.
    const second = { id: "metric_margin", label: "Dekningsgrad", status: "warn", detail: "ikke kontrollert mot kilden" };
    const partly = checksLine("nb", [...checks, second], "ok", false);
    expect(partly).toMatchObject({ tone: "pass", partly: true });
    expect(partly.text).toContain("Dekningsgrad: ikke kontrollert mot kilden.");
    expect(trustLine("nb", partly, "i dag kl. 12.00")).toBe("Delvis kontrollert, oppdatert i dag kl. 12.00");
    expect(checksLine("nb", checks, "stale", false).tone).toBe("wait");
    // After a new build the old finding is about another number. A table that lost its values is not an old finding.
    expect(checksLine("nb", failed, "stale", false)).toEqual({ tone: "warn", text: "Stemte ikke før siste oppdatering, og er ikke kontrollert etterpå." });
    const lost = { id: "lost_0", label: "En tabell bak tallet har mistet verdier", status: "warn", detail: "a i b er nå tom", left: "" };
    expect(checksLine("nb", [...checks, lost], "stale", false)).toEqual({ tone: "warn", text: "En tabell bak tallet har mistet verdier: a i b er nå tom." });
    expect(checksLine("nb", [], "ok", false).tone).toBe("wait");
  });
});

describe("somebody who sees a part", () => {
  it("gets the other number of a single name beside it", () => {
    const opening = { rows: [{ label: "Stavanger", value: 1.2, text: "1,2 timer" }], about: null, rest: null, total: null, where: null };
    const h = { value: 552, count: 1, metric: "stops", called: "driftsstanser", unit: null, top: { label: "Stavanger", value: 1.2, metric: "wait" }, opening } as unknown as Headline;
    expect(openedWith("nb", h)?.rest).toBe("552 driftsstanser.");
    expect(openedWith("nb", { ...h, top: { ...h.top!, metric: "stops" } })?.rest).toBeNull();
    expect(openedWith("nb", { ...h, count: 3 })?.rest).toBeNull();
    expect(openedWith("nb", { ...h, impossible: true })).toBeNull();
  });

  it("is told once what part it is", () => {
    const tile = (yours: string | null, problem: string | null = null) => ({ yours, problem }) as unknown as Tile;
    expect(partsSaid([tile("Avdeling: Stavanger."), tile("Avdeling: Stavanger."), tile(null), tile("Ikke tilgang.", "empty")])).toEqual(["Avdeling: Stavanger."]);
  });
});
