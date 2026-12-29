import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";

const api = { relations: vi.fn(), saveRelations: vi.fn(), suggestRelations: vi.fn(), listTables: vi.fn(() => Promise.resolve([])), describeTable: vi.fn(() => Promise.resolve({ columns: [] })) };
vi.mock("../api", () => ({ api }));
const { default: RelationsDialog } = await import("./RelationsDialog");
const { doesNotFollow } = await import("./why");

const FILE = { relations: [{ many: "gold.sales.customer_id", one: "gold.customer.id", active: true }], columns: {}, problems: [], file: "relations.yml", stamp: "s1" };
const FOUND = { many: "gold.order.city_id", one: "gold.city.id", why: "join", rows: 10, filled: 8, values: 3, missing: 1, columns: {} };
const open = async (props) => {
  render(<RelationsDialog onClose={vi.fn()} {...props} />);
  await act(async () => {});
};

beforeEach(() => {
  vi.clearAllMocks();
  api.relations.mockResolvedValue(FILE);
  api.saveRelations.mockImplementation((body) => Promise.resolve({ ...FILE, ...body, stamp: "s2" }));
  api.suggestRelations.mockResolvedValue({ relations: [FOUND], columns: [] });
});

describe("the relations between tables", () => {
  it("are turned off and taken away, and the dashboard is told", async () => {
    const onChange = vi.fn();
    await open({ onChange });
    fireEvent.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));
    expect(api.saveRelations).toHaveBeenLastCalledWith({ relations: [{ ...FILE.relations[0], active: false }], columns: {}, stamp: "s1" });
    fireEvent.click(screen.getByRole("button", { name: /Remove the relation/ }));
    await waitFor(() => expect(api.saveRelations).toHaveBeenLastCalledWith({ relations: [], columns: {}, stamp: "s2" }));
  });

  it("are suggested with what they were tried on, and only on when somebody says so", async () => {
    await open();
    expect(api.suggestRelations).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Look for relations" }));
    await screen.findByText("Your models join them, 1 of 3 values are not found there, 2 of 10 rows say nothing, and are left out when somebody presses one.");
    expect(api.saveRelations).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Turn on gold.order.city_id/ }));
    await waitFor(() => expect(api.saveRelations).toHaveBeenCalled());
    expect(api.saveRelations.mock.calls[0][0].relations[1]).toEqual({ many: FOUND.many, one: FOUND.one, active: true });
  });

  it("say so when somebody else has changed the file", async () => {
    api.saveRelations.mockRejectedValue(new Error("Somebody has changed the relations"));
    await open();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Somebody has changed the relations");
    expect(screen.getByRole("checkbox")).toBeChecked();
  });
});

describe("why a card does not follow", () => {
  it("is one sentence for each reason", () => {
    const name = (c) => c.toUpperCase();
    expect(doesNotFollow("en", [], {}, name)).toBe("");
    const said = doesNotFollow("en", ["a", "b", "c"], { a: "it is a budget", b: "it is a budget", c: "you do not have access to it" }, name);
    expect(said).toContain("A, B: it is a budget");
    expect(said).toContain("C: you do not have access to it");
  });
});
