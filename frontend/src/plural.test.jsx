import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen } from "@testing-library/react";
import { many } from "./plural";
import { AppDialogs } from "./shell/AppDialogs";

describe("many", () => {
  it("writes one as one", () => {
    expect([many(1, "row"), many(0, "row"), many(1234, "row"), many(2, "entry"), many(2, "day"), many(2, "match")])
      .toEqual(["1 row", "0 rows", "1,234 rows", "2 entries", "2 days", "2 matches"]);
  });
});

describe("a dialog that tells of something done", () => {
  it("has one button, and one that asks has two", () => {
    const shown = { title: "Snapshot restored", body: "1 downstream model rebuilt.", confirmLabel: "OK" };
    const { rerender } = render(<AppDialogs confirmDialog={{ ...shown, onlyOne: true }} resolveConfirm={vi.fn()} />);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["OK"]);
    rerender(<AppDialogs confirmDialog={shown} resolveConfirm={vi.fn()} />);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Cancel", "OK"]);
  });
});
