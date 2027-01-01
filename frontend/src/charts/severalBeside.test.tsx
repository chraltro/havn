import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import Bars from "./Bars";

it("gives each further number a column with its own name over it", () => {
  const { container } = render(
    <Bars rows={[["Aasen", 765913], ["Sande", 385285]]} aside={[["0,0", "0"], ["22,0", "2"]]} heads={["Forfalt (kr)", "Betaler vanligvis", "Siden siste betaling"]} name="Slik betaler kundene" locale="nb" />,
  );
  const [heads, first, second] = container.querySelectorAll("li");
  const beside = (li: Element) => [...li.querySelectorAll(".hv-bar-aside")].map((s) => s.textContent);
  expect(beside(heads)).toEqual(["Betaler vanligvis", "Siden siste betaling"]);
  expect(beside(first)).toEqual(["0,0", "0"]);
  expect(beside(second)).toEqual(["22,0", "2"]);
  expect((container.querySelector("ol") as HTMLElement).style.getPropertyValue("--hv-asides")).toBe("2");
});
