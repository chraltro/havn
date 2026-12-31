import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { api } from "../api";
import { DagPickerModal } from "./DagPickerModal";

it("shows every step as a box, and marks what is picked and what runs with it", async () => {
  const node = (id, schema) => ({ id, schema, kind: "transform", label: id.split(".")[1] });
  vi.spyOn(api, "getOrchestrationDag").mockResolvedValue({
    schemas: ["silver", "gold"], nodes: [node("silver.orders", "silver"), node("gold.sales", "gold")], edges: [{ source: "silver.orders", target: "gold.sales" }],
  });
  vi.spyOn(api, "planJob").mockResolvedValue({ steps: [{ step: 1, target: "silver.orders" }, { step: 2, target: "gold.sales" }], problems: [] });
  const onSave = vi.fn();
  render(<DagPickerModal initialTargets={[]} onCancel={vi.fn()} onSave={onSave} />);

  const sales = await screen.findByRole("button", { name: "gold.sales" });
  expect(sales.parentElement.style.border).toMatch(/^1px solid/);
  fireEvent.click(sales);
  expect(sales).toHaveAttribute("aria-pressed", "true");
  const orders = screen.getByRole("button", { name: "silver.orders" });
  await waitFor(() => expect(orders.parentElement.style.border).toMatch(/^1px dashed/));
  expect(orders).toHaveTextContent("runs too");
});
