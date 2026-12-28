import { expect, it } from "vitest";
import { more } from "./more";

it("says on a list whether there is more under its edge, also after scrolling", () => {
  const list = document.createElement("ul");
  Object.defineProperties(list, { scrollHeight: { value: 300 }, clientHeight: { value: 100 } });
  const leave = more(list)!;
  expect(list.hasAttribute("data-more")).toBe(true);
  list.scrollTop = 200;
  list.dispatchEvent(new Event("scroll"));
  expect(list.hasAttribute("data-more")).toBe(false);
  leave();
  list.scrollTop = 0;
  list.dispatchEvent(new Event("scroll"));
  expect(list.hasAttribute("data-more")).toBe(false);
});
