import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const auth = { authEnabled: true, currentUser: { username: "ingrid", role: "viewer" } };

vi.mock("./api", () => ({
  api: {
    updateMaskingPolicy: vi.fn(() => Promise.resolve({})),
    getMaskingMethods: () => Promise.resolve([{ id: "hash", name: "Hash", category: "general" }, { id: "redact", name: "Full Redact", category: "general" }]),
    listMaskingPolicies: () => Promise.resolve([{
      id: "p1", schema_name: "landing", table_name: "people", column_name: "ssn",
      method: "redact", method_config: {}, exempted_roles: ["admin"],
      covers: ["silver.people.ssn", "gold.people.ssn"], closed: ["gold.odd"],
    }, {
      id: "p2", schema_name: "landing", table_name: "people", column_name: "email",
      method: "redact", method_config: {}, exempted_roles: ["admin"], origin: "simple_view", people_see: true,
    }]),
    updateMaskingPolicy: vi.fn(() => Promise.resolve({})),
    listTables: () => Promise.resolve([{ schema: "landing", name: "people" }]),
    describeTable: () => Promise.resolve({ columns: [{ name: "salary", type: "DOUBLE" }, { name: "city", type: "VARCHAR" }] }),
  },
}));
vi.mock("./parts", () => ({
  together: { listUsers: () => Promise.resolve([{ username: "astrid", role: "admin" }, { username: "ingrid", role: "editor" }]) },
}));
vi.mock("./AuthContext", () => ({ useAuth: () => auth }));

const { api } = await import("./api");
const { default: MaskingPanel } = await import("./MaskingPanel");

describe("MaskingPanel", () => {
  it("offers no policy controls to a non-admin, whom the API would refuse", async () => {
    auth.currentUser = { username: "ingrid", role: "editor" };
    render(<MaskingPanel showConfirm={vi.fn()} />);
    expect(await screen.findByText("ssn")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Add policy/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("offers them to an admin", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    render(<MaskingPanel showConfirm={vi.fn()} />);
    expect(await screen.findByText("ssn")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Add policy/ }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Delete" }).length).toBe(2);
  });

  it("lets one person see several columns in one go", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    api.updateMaskingPolicy.mockClear();
    render(<MaskingPanel showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick all the policies shown" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: "ingrid" }));
    fireEvent.click(screen.getByRole("button", { name: "Save for these" }));
    await waitFor(() => expect(api.updateMaskingPolicy).toHaveBeenCalledTimes(2));
    expect(api.updateMaskingPolicy).toHaveBeenCalledWith("p1", { exempted_roles: ["admin"], exempted_users: ["ingrid"] });
  });

  it("names the column before a policy is deleted", async () => {
    const ask = vi.fn().mockResolvedValue(false);
    render(<MaskingPanel showConfirm={ask} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Delete" }))[0]);
    expect(ask.mock.calls[0][0]).toBe("Delete the policy on landing.people.ssn?");
  });

  it("says which policies come from the simple view", async () => {
    render(<MaskingPanel showConfirm={vi.fn()} />);
    const mark = await screen.findByText("Set in the simple view");
    expect(mark.closest("tr").textContent).toContain("email");
  });

  it("says who sees a column that is hidden from the language model, and lets an admin change it", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    render(<MaskingPanel showConfirm={vi.fn()} />);
    const row = (await screen.findByText("Set in the simple view")).closest("tr");
    expect(row.textContent).toMatch(/Hidden from the language model.*People see it/);
    fireEvent.click(screen.getByRole("button", { name: "Hide it from people there too" }));
    await waitFor(() => expect(api.updateMaskingPolicy).toHaveBeenCalledWith("p2", { people_see: false }));
  });

  it("sorts from header buttons and says which way", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    render(<MaskingPanel showConfirm={vi.fn()} />);
    await screen.findByText("ssn");
    const sortColumn = screen.getByRole("button", { name: "Column" });
    const th = sortColumn.closest("th");
    expect(th.hasAttribute("aria-sort")).toBe(false);

    fireEvent.click(sortColumn);
    expect(th.getAttribute("aria-sort")).toBe("ascending");
    fireEvent.click(sortColumn);
    expect(th.getAttribute("aria-sort")).toBe("descending");
  });

  it("brings the new-policy form into view with focus in it, and Condition opens from the keyboard", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    const original = Element.prototype.scrollIntoView;
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    try {
      render(<MaskingPanel showConfirm={vi.fn()} />);
      await screen.findByText("ssn");
      fireEvent.click(screen.getAllByRole("button", { name: /Add policy/ })[0]);

      const schema = await screen.findByRole("combobox", { name: "Schema" });
      expect(document.activeElement).toBe(schema);
      expect(scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });

      const toggle = screen.getByRole("button", { name: /Condition/ });
      expect(toggle.getAttribute("aria-expanded")).toBe("false");
      expect(screen.queryByLabelText("Condition column")).toBeNull();
      fireEvent.click(toggle);
      expect(toggle.getAttribute("aria-expanded")).toBe("true");
      expect(screen.getByLabelText("Condition column")).toBeTruthy();
      expect(screen.getByLabelText("Condition value")).toBeTruthy();
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it("names the button that dismisses an error", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    const { api } = await import("./api");
    const list = api.listMaskingPolicies;
    api.listMaskingPolicies = () => Promise.reject(new Error("boom"));
    try {
      render(<MaskingPanel showConfirm={vi.fn()} />);
      fireEvent.click(await screen.findByRole("button", { name: "Dismiss error" }));
      expect(screen.queryByText("boom")).toBeNull();
    } finally {
      api.listMaskingPolicies = list;
    }
  });

  it("hides for good unless something else is chosen, and warns of a hash on a number", async () => {
    auth.currentUser = { username: "astrid", role: "admin" };
    render(<MaskingPanel showConfirm={vi.fn()} />);
    await screen.findByText("ssn");
    fireEvent.click(screen.getAllByRole("button", { name: /Add policy/ })[0]);
    await screen.findByRole("option", { name: "landing" });
    expect(screen.getByLabelText("Masking method").value).toBe("redact");
    fireEvent.change(screen.getByLabelText("Schema"), { target: { value: "landing" } });
    await screen.findByRole("option", { name: "people" });
    fireEvent.change(screen.getByLabelText("Table"), { target: { value: "people" } });
    await screen.findByRole("option", { name: "salary" });
    fireEvent.change(screen.getByLabelText("Column"), { target: { value: "salary" } });
    expect(screen.queryByText(/few possible values/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Masking method"), { target: { value: "hash" } });
    expect(screen.getByText(/salary has few possible values/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Column"), { target: { value: "city" } });
    expect(screen.queryByText(/few possible values/)).toBeNull();
  });

  it("says where else a policy works", async () => {
    render(<MaskingPanel showConfirm={vi.fn()} />);
    const row = (await screen.findByText("ssn")).closest("tr");
    expect(row.textContent).toContain("Also hides: silver.people.ssn, gold.people.ssn");
    expect(row.textContent).toContain("could not be traced: gold.odd");
  });
});
