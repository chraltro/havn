import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Caveat } from "../parts/Basis";
import { TileBody } from "../parts/Tile";
import { nameOf, worded } from "../pages/Figure";
import { matchRoute } from "../route";
import { pressedOf, saidOnCard } from "../parts/pressed";
import type { Tile } from "../dashboards";
import { afterFigure, besideFigure, headlineSentence, largest, timeOf, unfinishedText } from "../summary";
import type { FigureOf, Headline, NumberChoice } from "../types";
import { show } from "./helpers";

const number = (over: Partial<NumberChoice>): NumberChoice => ({ metric: "revenue", label: null, description: null, used_in: null, splits: [], steps: [], ...over });

describe("the numbers a figure is put together from", () => {
  it("are called what an answer calls them, else what the page calls the column, else the name as words", () => {
    const got = worded(
      [
        number({ metric: "zeta_total" }),
        number({ metric: "monthly_revenue", splits: [{ name: "customer_name", label: null }] }),
        number({ metric: "profit", label: "Fortjeneste" }),
      ],
      "nb",
    );
    expect(got.map((n) => n.label)).toEqual(["Fortjeneste", "Omsetning", "Zeta total"]);
    expect(got[1].splits[0].label).toBe("Kunde");
  });

  it("are told apart by the answer they were last used in when two have the same word", () => {
    const got = worded(
      [number({ metric: "a", label: "Omsetning", used_in: "Omsetning per kunde" }), number({ metric: "b", label: "Omsetning", used_in: "Omsetning per måned" }), number({ metric: "c", label: "Kostnad", used_in: "Kostnader" })],
      "nb",
    );
    expect(got.map((n) => n.listed)).toEqual(["Kostnad", "Omsetning (Omsetning per kunde)", "Omsetning (Omsetning per måned)"]);
    // The answer it was used in tells two apart in the list, and is no part of the name of a new one.
    expect(got.map((n) => n.label)).toEqual(["Kostnad", "Omsetning", "Omsetning"]);
  });

  it("stand after the others when no saved answer has them", () => {
    const got = worded([number({ metric: "gross_margin_2026_09" }), number({ metric: "a", label: "Utestående", used_in: "Utestående per kunde" })], "nb");
    expect(got.map((n) => n.metric)).toEqual(["a", "gross_margin_2026_09"]);
  });

  it("give the figure a name from what was chosen", () => {
    const n = number({ label: "Omsetning", splits: [{ name: "customer", label: "Kunde" }] });
    const per = (s: string) => `Per ${s}`;
    expect(nameOf(n, "", "", per)).toBe("Omsetning");
    expect(nameOf(n, "customer", "", per)).toBe("Omsetning per kunde");
    expect(nameOf(n, "customer", "måned", per)).toBe("Omsetning per kunde, per måned");
  });

  it("has a page of its own, with the dashboard it goes on", () => {
    expect(matchRoute("/simple/figure")).toEqual({ page: "figure", to: null });
    expect(matchRoute("/simple/figure", "?to=d1")).toEqual({ page: "figure", to: "d1" });
  });
});

describe("what stands largest", () => {
  const all: FigureOf = { kind: "all", count: 16, adds: true };
  const say = (v: number) => `${v} kr`;

  it("is the name where the question is which one it is, with its number beside it and all of them after", () => {
    const lead = { label: "Borsett", value: 74 };
    expect(largest("nb", { value: 464, of: all, lead }, say)).toEqual({ text: "Borsett", said: ["74 kr"] });
    expect(besideFigure("nb", all, "464", null, lead)).toBe("I alt: 464.");
  });

  it("says which number it is where the answer has several", () => {
    expect(largest("nb", { value: -68698, called: "Driftsresultat" }, say)).toEqual({ text: "-68698 kr", said: ["Driftsresultat"], apart: false });
    expect(largest("nb", { value: 464, of: all }, say)).toMatchObject({ text: "464 kr", said: ["til sammen"] });
    expect(largest("nb", { value: 464, of: all, called: "driftsstanser" }, say)?.said).toEqual(["driftsstanser til sammen"]);
    // The unit is after the number, and is not said twice.
    expect(largest("nb", { value: 4, unit: "dager", called: "dager for sent i snitt" }, say)?.said).toEqual(["for sent i snitt"]);
    expect(largest("nb", { value: null }, say)).toBeNull();
  });

  it("says what a name is the largest of", () => {
    const lead = { label: "Lønn", value: 289 };
    expect(largest("nb", { value: 491, of: all, lead, among: "utenom varekostnad" }, say)?.among).toBe("utenom varekostnad");
    // A figure that is no list and names nobody has its own words for what it is of.
    expect(largest("nb", { value: 491, among: "i nettbutikken" }, say)?.among).toBeUndefined();
  });
});

describe("the time beside a figure", () => {
  const head = (over: Partial<Headline>) => ({ value: 5, metric: "x", grain: null, period: null, ...over }) as Headline;

  it("is the period, and how far one that is not over has come", () => {
    expect(timeOf("nb", head({ grain: "month", period: "2026-11-01" }))).toBe("i november 2026");
    expect(timeOf("nb", head({ held: ["2024-12-01", "2027-01-01"], so_far: { day: "2026-12-28" } }))).toBe("siden desember 2024, til og med 28. desember 2026");
    expect(timeOf("nb", head({ held: ["2026-12-01", "2027-01-01"], so_far: { day: "2026-12-28" } }))).toBe("desember 2026, hittil til og med 28. desember");
    expect(timeOf("nb", head({ grain: "month", period: "2026-12-01", so_far: { day: "2026-12-27" } }))).toBe("i desember 2026, hittil til og med 27. desember");
    expect(timeOf("en", head({ grain: "month", period: "2026-12-01", so_far: { day: null } }))).toBe("in December 2026, not finished yet");
  });

  it("is the day a balance stands at, or the period its name gives", () => {
    expect(timeOf("nb", head({ as_of: "2026-10-31" }))).toBe("per 31. okt. 2026");
    expect(timeOf("nb", head({ as_of: "2026-10-31", held: ["2025-01-01", "2026-11-01"] }))).toBe("januar 2025 til oktober 2026");
    expect(timeOf("nb", head({ about: ["month", "2026-10-01"] }))).toBe("i oktober 2026");
    expect(timeOf("nb", head({}))).toBeNull();
  });

  it("is a day without a word before it, and stands apart from the number it follows", () => {
    expect(timeOf("nb", head({ grain: "day", period: "2026-12-27" }))).toBe("27. des. 2026");
    expect(timeOf("en", head({ grain: "day", period: "2026-12-27" }))).toBe("on 27 Dec 2026");
    const named = { text: "Drill", said: ["−68 kr"] };
    expect(afterFigure("nb", head({ held: ["2026-01-01", "2027-01-01"] }), { ...named, among: "i nettbutikken" })).toBe("−68 kr, 2026, i nettbutikken");
    expect(afterFigure("nb", head({ grain: "month", period: "2026-11-01" }), named)).toBe("−68 kr i november 2026");
    expect(afterFigure("nb", head({ about: ["month", "2026-10-01"] }), { text: "5", said: ["Oktober 2026", "alle til sammen"] })).toBe("Oktober 2026, alle til sammen");
  });

  it("is said in the same way under a chart", () => {
    expect(unfinishedText("nb", { at: "2026-12-01", until: null, day: "2026-12-27" }, "month")).toBe("Desember 2026 er ikke ferdig ennå, og går til og med 27. desember.");
  });
});

describe("the page behind a card", () => {
  const card = { answer: "margin", value: 39.85, unit: "%", title: "Margin" } as Tile;
  const page = (value: number) => ({ value }) as Headline;
  const state = pressedOf("en", card, "in total, January to November 2026")!;

  it("says what the card said when it shows another number", () => {
    expect(saidOnCard(state, "margin", page(40.73))).toBe("39.9%, in total, January to November 2026");
  });
  it("says nothing when it is the same, or when another way led there", () => {
    expect(saidOnCard(state, "margin", page(39.85))).toBeNull();
    expect(saidOnCard(state, "revenue", page(1))).toBeNull();
    expect(saidOnCard(null, "margin", page(1))).toBeNull();
  });
});

describe("the first page is short", () => {
  afterEach(() => vi.restoreAllMocks());

  it("cuts a long warning after two lines, and a press shows all of it", async () => {
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(80);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(40);
    show(<Caveat text="Regnskapet har ingen finansposter. Det gjelder hele 2026." short />);
    // The sentence that is there is a whole one.
    expect(document.querySelector(".sv-caveat")).toHaveTextContent(/finansposter\. Les mer$/);
    await userEvent.click(screen.getByRole("button", { name: "Les mer" }));
    expect(screen.getByText("Regnskapet har ingen finansposter. Det gjelder hele 2026.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows a warning whole where it fits, and on the answer", () => {
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(40);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(40);
    show(<Caveat text="Kort." short />);
    show(<Caveat text="Lang." />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("cuts it in a tile with a height of its own, where it would push the chart out", () => {
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(80);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(40);
    const tile = { id: "a", title: "Salg", form: "figure", value: 1, unit: "kr", caveat: "Regnet etter fakturadato. Et annet svar går etter ordredato." } as unknown as Tile;
    const { unmount } = show(<TileBody tile={tile} fit />);
    expect(screen.getByRole("button", { name: "Les mer" })).toBeInTheDocument();
    unmount();
    show(<TileBody tile={tile} />);
    expect(screen.queryByRole("button", { name: "Les mer" })).toBeNull();
  });

  it("says how many there are, and what they come to, once", () => {
    const h = {
      value: 4769850, unit: "kr", metric: "x", grain: null, period: null, previous: null, periods: [], count: 20, top: null,
      lead: { label: "Plugger", value: 64939 }, of: { kind: "all", count: 20, adds: true },
    } as unknown as Headline;
    expect(headlineSentence("nb", h, ["product_name", "x"]).replace(/\s/g, " ")).toBe("I alt: 4 769 850 kr.");
    const three = { ...h, value: 491240, of: { kind: "listed", count: 3, value: -196986, of: 20, order: "asc" } } as unknown as Headline;
    expect(headlineSentence("nb", three, ["product_name", "x"]).replace(/\s/g, " ")).toBe("I alt: 491 240 kr.");
    // "alle 26 til sammen" stands beside the figure.
    expect(headlineSentence("nb", { ...h, lead: null, count: 20 } as unknown as Headline, ["product_name", "x"])).toBe("");
  });

  it("says that a period is not over in few words where the answer's page has the day", () => {
    const h = { value: 5, metric: "x", grain: "month", period: "2026-12-01", so_far: { day: "2026-12-27" } } as Headline;
    expect(timeOf("nb", h, true)).toBe("hittil i desember 2026");
    expect(timeOf("en", h, true)).toBe("so far in December 2026");
  });
});
