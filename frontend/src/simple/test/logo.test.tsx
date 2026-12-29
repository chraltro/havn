import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { OwnLogo } from "../pages/Settings";
import Logo, { forgetLogo } from "../parts/Logo";
import { serve, show } from "./helpers";

const LOGO = "data:image/png;base64,iVBORw0KGgo=";

describe("the logo", () => {
  beforeEach(forgetLogo);

  it("is nowhere before the company has one", async () => {
    const calls = serve(() => ({ body: { logo: null } }));
    const { container } = show(<Logo />);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(container.querySelector("img")).toBeNull();
  });

  it("is chosen in the settings, and a file of another kind is refused before it is sent", async () => {
    let kept: string | null = null;
    const calls = serve((url, init) => {
      if (url.startsWith("PUT")) kept = JSON.parse(String(init?.body)).picture;
      return { body: url.includes("/simple/logo") ? { logo: kept } : {} };
    });
    const user = userEvent.setup({ applyAccept: false });
    const { container } = show(<OwnLogo />);
    await screen.findByRole("button", { name: "Velg fil" });
    const field = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    await user.upload(field, new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }));
    expect(calls.some((c) => c.at.startsWith("PUT"))).toBe(false);
    await user.upload(field, new File([Uint8Array.from(atob("iVBORw0KGgo="), (x) => x.charCodeAt(0))], "logo.png", { type: "image/png" }));
    await screen.findByRole("button", { name: "Velg en annen" });
    expect(container.querySelector("img.sv-logo")).toHaveAttribute("src", LOGO);
    await user.click(screen.getByRole("button", { name: "Ta bort" }));
    await screen.findByRole("button", { name: "Velg fil" });
  });
});
