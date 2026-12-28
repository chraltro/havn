import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import OutputPanel from "./OutputPanel";

function output(message) {
  return [{ ts: "12:00:00", type: "info", message }];
}

describe("OutputPanel file links", () => {
  beforeEach(() => {
    // jsdom does not implement scrollIntoView.
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("opens a lint location from the keyboard", () => {
    const onOpenFile = vi.fn();
    render(<OutputPanel output={output("transform/silver/foo.sql:19:20 trailing whitespace")} onOpenFile={onOpenFile} />);

    const link = screen.getByRole("button", { name: "Open transform/silver/foo.sql at line 19" });
    expect(link.tabIndex).toBe(0);
    fireEvent.keyDown(link, { key: "Enter" });
    expect(onOpenFile).toHaveBeenCalledWith("transform/silver/foo.sql", 19, 20);
  });

  it("opens a model named in a status line, by click or by Space", () => {
    const onOpenFile = vi.fn();
    render(<OutputPanel output={output("Building silver.orders...")} onOpenFile={onOpenFile} />);

    const link = screen.getByRole("button", { name: "Open transform/silver/orders.sql" });
    fireEvent.click(link);
    fireEvent.keyDown(link, { key: " " });
    expect(onOpenFile).toHaveBeenCalledTimes(2);
    expect(onOpenFile).toHaveBeenLastCalledWith("transform/silver/orders.sql", 1, 1);
  });

  it("opens the line a traceback names, and leaves files outside the project as text", () => {
    const onOpenFile = vi.fn();
    const said = 'Sync error\n  File "ingest/orders.py", line 14, in <module>\n  File "/usr/lib/python3/json/decoder.py", line 3, in decode';
    render(<OutputPanel output={output(said)} onOpenFile={onOpenFile} />);
    fireEvent.click(screen.getByRole("button", { name: "Open ingest/orders.py" }));
    expect(onOpenFile).toHaveBeenCalledWith("ingest/orders.py", 14, 1);
    expect(screen.queryByRole("button", { name: /decoder/ })).not.toBeInTheDocument();
  });

  it("opens a path inside a message from the keyboard", () => {
    const onOpenFile = vi.fn();
    render(<OutputPanel output={output("Exported 31 rows to output/report.csv")} onOpenFile={onOpenFile} />);

    fireEvent.keyDown(screen.getByRole("button", { name: "Open output/report.csv" }), { key: "Enter" });
    expect(onOpenFile).toHaveBeenCalledWith("output/report.csv", 1, 1);
  });
});
