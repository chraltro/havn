import { cleanup, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../AuthContext";
import TimeChart from "../../charts/TimeChart";
import Settings from "../pages/Settings";
import { applyTextSize, chooseTextSize, useZoom } from "../textSize";
import { serve, show } from "./helpers";

const root = document.documentElement;
const said = () => root.style.getPropertyValue("--sv-text");

beforeEach(() => localStorage.clear());
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  root.style.cssText = "";
});

describe("the size of the text on the page", () => {
  it("is chosen in the settings, in three steps, and remembered", async () => {
    serve(() => ({ body: { logins: false, can_manage: false, people: [] } }));
    applyTextSize();
    expect(said()).toBe("1");
    show(
      <AuthProvider>
        <Settings />
      </AuthProvider>,
    );
    const field = await screen.findByLabelText("Tekststørrelse");
    expect(field.querySelectorAll("option")).toHaveLength(3);
    await userEvent.selectOptions(field, "Størst");
    expect(said()).toBe("1.4");
    root.style.cssText = "";
    applyTextSize();
    expect(said()).toBe("1.4");
  });

  it("follows the text size of an iPad, and what is chosen comes on top of it, within bounds", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    vi.stubGlobal("CSS", { supports: () => true });
    const real = getComputedStyle;
    let size = "20.4px";
    vi.stubGlobal("getComputedStyle", (e: Element) => (e.tagName === "SPAN" ? { fontSize: size } : real(e)));
    applyTextSize();
    expect(said()).toBe("1.2");
    chooseTextSize("large");
    expect(said()).toBe("1.44");
    size = "53px";
    applyTextSize();
    expect(said()).toBe("2");
  });

  it("is in the charts too", () => {
    root.style.fontSize = "24px";
    show(<TimeChart points={[["2026-10-01", 5], ["2026-11-01", 7]]} form="columns" grain="month" unit={null} name="Salg" locale="nb" />);
    expect(document.querySelector<SVGSVGElement>("svg")!.style.fontSize).toBe("18.75px");
  });
});

describe("two fingers", () => {
  it("make a page that is there to be read larger, and no other", () => {
    const view = document.head.appendChild(Object.assign(document.createElement("meta"), { name: "viewport", content: "width=device-width, maximum-scale=1.0" }));
    const Page = () => (useZoom(), null);
    show(<Page />);
    expect(root).toHaveClass("sv-zoom");
    expect(view.content).toContain("maximum-scale=5");
    cleanup();
    expect(root).not.toHaveClass("sv-zoom");
    expect(view.content).toBe("width=device-width, maximum-scale=1.0");
    view.remove();
  });
});
