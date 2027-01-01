import { expect, it } from "vitest";
import { BUILD, showBuild } from "./build";

it("shows which build this is once, and nothing when there is none", () => {
  showBuild("");
  expect(document.querySelector(".hv-build")).toBeNull();
  showBuild("0.9.3.7");
  showBuild("0.9.3.8");
  expect([...document.querySelectorAll(".hv-build")].map((e) => e.textContent)).toEqual(["0.9.3.7"]);
  expect(BUILD).toMatch(/^(\d+\.\d+\.\d+\.\d+)?$/);
});
