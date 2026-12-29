import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor, renderHook, act } from "@testing-library/react";

const saveFile = vi.fn();
const createNotebook = vi.fn(() => Promise.resolve({ title: "n", cells: [] }));
const createModel = vi.fn(() => Promise.resolve({ path: "transform/bronze/lise_try.sql" }));
vi.mock("./api", () => ({ api: {
  saveFile: (...a) => saveFile(...a), createNotebook: (...a) => createNotebook(...a), createModel: (...a) => createModel(...a),
  listModels: () => Promise.resolve([{ full_name: "gold.pay" }, { full_name: "gold.sales" }]),
  exampleUnitTest: (m) => Promise.resolve({ path: `tests/unit/${m.split(".")[1]}.yml`, content: `model: ${m}` }),
} }));
const { default: NewModelDialog } = await import("./NewModelDialog");
const { useFileActions } = await import("./shell/useFileActions");

function make(type, name) {
  const onCreated = vi.fn();
  render(<NewModelDialog onClose={() => {}} onCreated={onCreated} />);
  fireEvent.change(screen.getByLabelText("Type"), { target: { value: type } });
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: name } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  return onCreated;
}

describe("the New dialog", () => {
  it.each([
    ["model", "lise_try", "transform/bronze/lise_try.sql"],
    ["notebook", "look", "notebooks/look.dpnb"],
    ["ingest", "shop", "ingest/shop.py"],
  ])("tells where the new %s is, so that it can be opened", async (type, name, path) => {
    saveFile.mockResolvedValue({});
    const onCreated = make(type, name);
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(expect.objectContaining({ path })));
  });

  it("makes a unit test with the model's own tables, and opens the one there is", async () => {
    saveFile.mockResolvedValue({});
    const onCreated = vi.fn();
    render(<NewModelDialog onClose={() => {}} onCreated={onCreated} about="gold.pay" start="test" />);
    await screen.findByRole("option", { name: "gold.sales" });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith({ path: "tests/unit/pay.yml" }));
    expect(saveFile).toHaveBeenLastCalledWith("tests/unit/pay.yml", "model: gold.pay", { createOnly: true });
    onCreated.mockClear();
    saveFile.mockRejectedValue(Object.assign(new Error("exists"), { conflict: true }));
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith({ path: "tests/unit/pay.yml", already: true }));
  });

  it("never writes over a script that is there", async () => {
    saveFile.mockRejectedValue(Object.assign(new Error("exists"), { conflict: true }));
    const onCreated = make("ingest", "shop");
    expect(await screen.findByText("ingest/shop.py is there already. Choose another name.")).toBeInTheDocument();
    expect(saveFile).toHaveBeenLastCalledWith("ingest/shop.py", expect.any(String), { createOnly: true });
    expect(onCreated).not.toHaveBeenCalled();
  });
});

describe("what happens to a new file", () => {
  function actions() {
    const calls = { loadFiles: vi.fn(() => Promise.resolve()), addOutput: vi.fn(), openFile: vi.fn(() => true) };
    const { result } = renderHook(() => useFileActions({ ...calls, tabs: {} }));
    return { ...calls, now: result.current };
  }

  it("is opened", async () => {
    const { now, openFile, loadFiles } = actions();
    await act(() => now.openCreated("transform/bronze/lise_try.sql"));
    expect(loadFiles).toHaveBeenCalled();
    expect(openFile).toHaveBeenCalledWith("transform/bronze/lise_try.sql");
  });

  it.each([
    ["transform/silver/a.sql", "@config materialized=table, schema=silver\n\nSELECT 1\n"],
    ["queries/a.sql", "SELECT 1\n"],
  ])("starts %s the way the files havn writes do", async (path, text) => {
    saveFile.mockResolvedValue({});
    const { now } = actions();
    await act(() => now.createFile(path));
    expect(saveFile).toHaveBeenLastCalledWith(path, text, { createOnly: true });
  });
});
