import { afterEach, describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import Onboarding from "./Onboarding";
import { SECTIONS } from "./navigation";
import { stubPhone } from "./testPhone";

const tour = () => render(<Onboarding isOpen onComplete={vi.fn()} onNavigate={vi.fn()} tables={[]} files={[]} />);

describe("the welcome tour's cards", () => {
  afterEach(() => vi.unstubAllGlobals());

  it.each([["a wide window", false], ["a phone", true]])("name the pages as the menu does, in %s", async (_, phone) => {
    if (phone) stubPhone();
    tour();
    fireEvent.click(screen.getByRole("button", { name: /^Next/ }));
    const text = (await screen.findByRole("heading", { name: "Finding Your Way" })).parentElement.textContent;
    for (const { label } of SECTIONS) expect(text).toContain(label);
    expect(text).not.toMatch(/Develop|Explore|Configure|Overview/);
  });

  it("are as wide as the screen on a phone and above the bottom bar", () => {
    stubPhone();
    tour();
    const card = document.querySelector(".havn-tour").parentElement;
    expect(card).toHaveStyle({ position: "fixed", left: "12px", right: "12px", bottom: "70px" });
  });
});
