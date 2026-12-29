import { expect, it } from "vitest";
import { CHART_TYPES } from "./charts/types";
import { PICTURED } from "./WidgetIcon";

it("has a picture for every type of chart", () => {
  expect(CHART_TYPES.map((t) => t.id).filter((id) => !PICTURED.includes(id))).toEqual([]);
});
