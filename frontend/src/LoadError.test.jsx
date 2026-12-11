import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import LoadError, { loadErrorMessage } from "./LoadError";

describe("LoadError", () => {
  it("names what failed and why, and offers Retry", () => {
    const onRetry = vi.fn();
    render(<LoadError what="anomalies" error={new Error("database is locked")} onRetry={onRetry} />);

    expect(screen.getByRole("alert").textContent).toContain("Could not load anomalies: database is locked");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("has no Retry button without a handler", () => {
    render(<LoadError what="tables" error="503" />);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("accepts a message string or an Error", () => {
    expect(loadErrorMessage("boom")).toBe("boom");
    expect(loadErrorMessage(new Error("bang"))).toBe("bang");
    expect(loadErrorMessage(null)).toBe("");
  });
});
