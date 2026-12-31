import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Choose, Saving, Tick } from "./Held";

afterEach(cleanup);

const page = (saving: boolean, value: string, on: boolean) => (
  <Saving.Provider value={saving}>
    <Choose aria-label="as" value={value}>
      <option value="bars">Bars</option>
      <option value="pie">Pie</option>
    </Choose>
    <Tick aria-label="on" checked={on} />
  </Saving.Provider>
);
const now = () => [(screen.getByRole("combobox") as HTMLSelectElement).value, (screen.getByRole("checkbox") as HTMLInputElement).checked];

it("shows what was picked while it is being saved, and what was there before when it could not be", () => {
  const { rerender } = render(page(false, "bars", false));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "pie" } });
  fireEvent.click(screen.getByRole("checkbox"));
  rerender(page(true, "bars", false));
  expect(now()).toEqual(["pie", true]);
  rerender(page(true, "pie", false));
  expect(now()).toEqual(["pie", true]);
  rerender(page(false, "pie", false));
  expect(now()).toEqual(["pie", false]);
});
