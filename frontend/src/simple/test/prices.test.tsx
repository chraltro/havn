import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { Names } from "../parts/Opening";
import Over from "../parts/Over";
import Prices from "../parts/Prices";
import type { Opening, OpeningRow } from "../types";
import { show } from "./helpers";

afterEach(cleanup);

const price = { now: "2 390 kr", must: "2 756 kr", enough: false, vat: { now: "2 988 kr", must: "3 445 kr", label: "Med 25 % mva" }, said: "", note: "Uten mva." };
const rows: OpeningRow[] = [
  { label: "Drill 18 V", value: -71574, text: "−71 574 kr", detail: { lines: ["Drill 18 V: 313 solgt."], price } },
  { label: "Borsett", value: -57467, text: "−57 467 kr", detail: { lines: ["Borsett: 3 805 solgt."], price: { ...price, now: "149 kr", must: "175 kr" } } },
];

it("a press on a name opens why, what it sells for and what it must cost, and another press closes it", async () => {
  show(<Names of={{ rows } as Opening} label="Varene" more />);
  expect(screen.queryByText("Drill 18 V: 313 solgt.")).toBeNull();
  await userEvent.click(screen.getByText("−71 574 kr"));
  expect(screen.getByText("Drill 18 V: 313 solgt.")).toBeInTheDocument();
  for (const text of ["2 390 kr", "2 756 kr", "2 988 kr", "3 445 kr"]) expect(screen.getByText(text)).toBeInTheDocument();
  await userEvent.click(screen.getByText("−57 467 kr"));
  expect(screen.queryByText("Drill 18 V: 313 solgt."), "one at a time").toBeNull();
  await userEvent.click(screen.getByText("−57 467 kr"));
  expect(screen.queryByText("Borsett: 3 805 solgt.")).toBeNull();
});

it("the prices of all of them are a list with now and must beside each other", () => {
  show(<Prices rows={rows} />);
  const drill = screen.getByRole("rowheader", { name: "Drill 18 V" }).closest("tr")!;
  expect(within(drill).getAllByRole("cell").map((c) => c.textContent)).toEqual(["2 390 kr", "2 756 kr"]);
  expect(screen.getAllByText("Med 25 % mva")).toHaveLength(2);
});

it("the time stands in words, and is changed there", async () => {
  const pick = vi.fn();
  const time = { id: "this_year", label: "I år", choices: [{ id: "this_year", label: "I år" }, { id: "last_year", label: "I fjor" }] };
  const { rerender } = show(<Over time={time as never} pick={pick} />);
  await userEvent.selectOptions(screen.getByRole("combobox"), "I fjor");
  expect(pick).toHaveBeenCalledWith("last_year");
  rerender(<Over time={time as never} />);
  expect(screen.queryByRole("combobox"), "a reader of a link only reads it").toBeNull();
  expect(screen.getByText("I år")).toBeInTheDocument();
});
