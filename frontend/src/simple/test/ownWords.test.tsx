import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import Told from "../parts/Told";
import { useLeftOut } from "../parts/Picture";
import { headlineSentence } from "../summary";
import type { Headline } from "../types";

const LINE = "I samme tempo som det siste halvåret rekker dette i omtrent 3 måneder.";
const told = { lines: [LINE, "12 000 kr av dette er skattetrekk."], page: "cash" as const };

it("says the lines and leads to the page that says more", () => {
  render(<Told of={told} className="sv-cap" />);
  expect(screen.getByText(told.lines.join(" "))).toBeTruthy();
  expect(screen.getByRole("link").getAttribute("href")).toBe("/simple/cash");
});

it("has no link for a reader who cannot open it, and nothing when there is nothing", () => {
  const { container, rerender } = render(<Told of={told} className="sv-cap" away />);
  expect(screen.queryByRole("link")).toBeNull();
  rerender(<Told of={null} className="sv-cap" />);
  expect(container.textContent).toBe("");
});

it("is in the sentence under the figure, also on a page somebody shared", () => {
  const h = { value: 617230, metric: "bank_balance", unit: "kr", grain: "month", period: "2026-12-01", previous: 1050088, previous_period: "2026-11-01", count: null, top: null, periods: [], also: [], told } as unknown as Headline;
  expect(headlineSentence("nb", h, [], true)).toContain(LINE);
});

it("names a number that is not drawn, and why", () => {
  const Note = () => <p>{useLeftOut({ names: null, shown: null, order: "own", gaps: [{ metric: "months_left", label: "Måneder" }] })}</p>;
  render(<Note />);
  expect(screen.getByText(/^(Måneder er ikke tegnet|Måneder is not drawn)/)).toBeTruthy();
});
