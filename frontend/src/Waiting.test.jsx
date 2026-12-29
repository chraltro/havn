import { describe, it, expect } from "vitest";
import React from "react";
import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import Waiting from "./Waiting";

describe("Waiting", () => {
  it("says what a long wait is for, and does not name what it does not know", () => {
    const { rerender } = render(<Waiting label="Loading contracts" />);
    expect(screen.getByRole("status", { name: "Loading contracts" }).textContent).toBe("Loading contracts");
    expect(readFileSync("src/waiting.css", "utf8")).toMatch(/\.havn-waiting-for \{[^}]*3s backwards/);
    rerender(<Waiting />);
    expect(screen.getByRole("status", { name: "Loading" }).textContent).toBe("");
  });
});
