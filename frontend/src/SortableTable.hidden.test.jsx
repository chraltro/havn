import React from "react";
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import SortableTable from "./SortableTable";

it("tells a hidden value from a missing one", () => {
  render(<SortableTable columns={["name", "salary"]} rows={[[null, null]]} hiddenColumns={{ salary: "null" }} />);
  const cells = screen.getAllByRole("cell").map((c) => c.textContent);
  expect(cells).toEqual(["NULL", "hidden"]);
  expect(screen.getByRole("columnheader", { name: /salary/ })).toContainElement(screen.getByRole("img", { name: "Hidden from you" }));
});
