import { afterEach, describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import NavRail from "./NavRail";
import { SECTIONS } from "./navigation";

describe("NavRail preloading", () => {
  it("asks for a destination's page on hover and on keyboard focus, before the click", () => {
    const onPreload = vi.fn();
    const onNavigate = vi.fn();
    render(<NavRail sections={SECTIONS} activeSection="Overview" onNavigate={onNavigate} onPreload={onPreload} onToggleAgent={() => {}} />);

    fireEvent.mouseEnter(screen.getByRole("button", { name: /^Data/ }));
    expect(onPreload).toHaveBeenLastCalledWith("Data");
    fireEvent.focus(screen.getByRole("button", { name: /^Settings/ }));
    expect(onPreload).toHaveBeenLastCalledWith("Configure");
    fireEvent.mouseEnter(screen.getByRole("button", { name: /^Agent/ }));
    expect(onPreload).toHaveBeenLastCalledWith("agent");
    expect(onNavigate).not.toHaveBeenCalled();
  });

  it("works without an onPreload handler", () => {
    render(<NavRail sections={SECTIONS} activeSection="Overview" onNavigate={() => {}} onToggleAgent={() => {}} />);
    expect(() => fireEvent.mouseEnter(screen.getByRole("button", { name: /^Build/ }))).not.toThrow();
  });
});

describe("NavRail's way to the simple view", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
    localStorage.clear();
  });

  // The config is read once per page load, so each case gets a fresh module.
  async function rail(config) {
    vi.resetModules();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(config), { headers: { "Content-Type": "application/json" } })));
    const { default: Fresh } = await import("./NavRail");
    render(<Fresh sections={SECTIONS} activeSection="Overview" onNavigate={() => {}} onToggleAgent={() => {}} />);
  }

  it("is there when the project has it on, and remembers the choice", async () => {
    await rail({ enabled: true, default_view: "engineer", locale: "nb" });
    const link = await screen.findByRole("link", { name: "Simple view" });
    expect(link).toHaveAttribute("href", "/simple");
    link.addEventListener("click", (e) => e.preventDefault());
    fireEvent.click(link);
    expect(localStorage.getItem("havn_view")).toBe("simple");
  });

  it("is not there when the project has it off", async () => {
    await rail({ enabled: false, default_view: "engineer", locale: "nb" });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    await Promise.resolve();
    expect(screen.queryByRole("link", { name: "Simple view" })).toBeNull();
  });
});
