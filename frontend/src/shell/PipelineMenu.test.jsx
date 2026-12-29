import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const getLintFixes = vi.fn();
vi.mock("../api", () => ({ api: { getLintFixes: () => getLintFixes() } }));
vi.mock("./FileCompare", () => ({ default: ({ disk, mine }) => <pre>{`${disk} -> ${mine}`}</pre> }));

const { PipelineMenu } = await import("./PipelineMenu");

function menu(props = {}) {
  const did = { onRunPipeline: vi.fn(), onLint: vi.fn(), onContracts: vi.fn(), onCancel: vi.fn() };
  render(<PipelineMenu running={false} {...did} {...props} />);
  fireEvent.click(screen.getByLabelText("Open run menu"));
  return did;
}

describe("the run menu", () => {
  it("lints without changing a file", () => {
    const { onLint } = menu();
    fireEvent.click(screen.getByRole("button", { name: "Lint" }));
    expect(onLint).toHaveBeenCalledWith(false);
  });

  it("shows what a fix changes before it changes it", async () => {
    getLintFixes.mockResolvedValue({ files: [{ path: "transform/a.sql", before: "old", after: "new" }, { path: "transform/b.sql", before: "x", after: "y" }] });
    const { onLint } = menu();
    fireEvent.click(screen.getByRole("button", { name: "Fix lint issues..." }));
    expect(await screen.findByText("old -> new")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onLint).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText("Open run menu"));
    fireEvent.click(screen.getByRole("button", { name: "Fix lint issues..." }));
    fireEvent.click(await screen.findByRole("button", { name: "Change 2 files" }));
    await waitFor(() => expect(onLint).toHaveBeenCalledWith(true));
  });

  it("closes with Escape, and focus goes back to the button", () => {
    menu();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByLabelText("Open run menu"));
  });

  it("has on the button itself whether anything is sent out", () => {
    menu({ steps: { ingest: 1, transform: 3, export: 2 } });
    expect(screen.getByRole("button", { name: "Run and export" }).title).toBe("Loads 1 source, builds 3 models and runs 2 exports. The exports send data out.");
    expect(screen.getByText("Export sends data out of havn.")).toBeInTheDocument();
  });

  it("does not speak of exports where there are none", () => {
    menu({ steps: { ingest: 1, transform: 3, export: 0 } });
    expect(screen.getByRole("button", { name: "Run pipeline" }).title).toContain("Nothing is sent out.");
    expect(screen.getByRole("button", { name: /Run everything$/ })).toBeInTheDocument();
  });

  it("says that a full run also exports, and runs only the ticked steps", () => {
    const { onRunPipeline } = menu();
    expect(screen.getByRole("button", { name: /Run everything, exports too/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Export" }));
    fireEvent.click(screen.getByRole("button", { name: /Run selected/ }));
    expect(onRunPipeline).toHaveBeenCalledWith(["ingest", "transform"], false);
  });
});
