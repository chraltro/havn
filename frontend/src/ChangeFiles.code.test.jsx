import { expect, it } from "vitest";
import React from "react";
import { render } from "@testing-library/react";
import { WithCode } from "./ChangeFiles";

it("shows what stands between backticks as code, and the rest as it was written", () => {
  const { container } = render(<WithCode text={"Use `unique(id)` here:\n```yaml\nname: pay\n  a: 1\n```\nand *not* `this"} />);
  expect([...container.querySelectorAll("code")].map((c) => c.textContent)).toEqual(["unique(id)", "name: pay\n  a: 1"]);
  expect(container.textContent).toContain("and *not* `this");
  expect(container.textContent).not.toContain("```");
});
