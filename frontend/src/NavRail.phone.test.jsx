import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { SECTIONS } from "./navigation";
import { stubPhone } from "./testPhone";

const USER = { username: "kari", display_name: "Kari Nordmann", role: "admin" };

describe("NavRail on a phone", () => {
  beforeEach(() => vi.resetModules());
  afterEach(() => vi.unstubAllGlobals());

  async function bar({ simpleView = true, ...props } = {}) {
    const phone = stubPhone();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ enabled: simpleView, default_view: "simple", locale: "nb" }),
      { headers: { "Content-Type": "application/json" } },
    )));
    const { default: NavRail } = await import("./NavRail");
    const on = { onNavigate: vi.fn(), onToggleAgent: vi.fn(), onOpenFiles: vi.fn(), onLogout: vi.fn() };
    render(<NavRail sections={SECTIONS} activeSection="Overview" currentUser={USER} {...on} {...props} />);
    return { ...on, phone };
  }

  function openMore() {
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    return within(screen.getByRole("dialog", { name: "More" }));
  }

  it("has the main pages in the bar and the rest under More", async () => {
    await bar();
    const nav = screen.getByRole("navigation");
    for (const name of [/^Home/, /^Build/, /^Data/, /^Observe/, /^Ship/]) {
      expect(within(nav).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(within(nav).queryByRole("button", { name: /^Settings/ })).toBeNull();
    const more = openMore();
    expect(await more.findByRole("link", { name: "Simple view" })).toHaveAttribute("href", "/simple");
    expect(more.getByText("Kari Nordmann")).toHaveTextContent("admin");
  });

  it.each([
    ["Files and tables", "onOpenFiles", []],
    ["Agent", "onToggleAgent", []],
    ["Settings", "onNavigate", ["Configure"]],
    ["Logout", "onLogout", []],
  ])("%s does its thing and closes the sheet", async (name, handler, args) => {
    const on = await bar();
    fireEvent.click(openMore().getByRole("button", { name }));
    expect(on[handler]).toHaveBeenCalledTimes(1);
    if (args.length) expect(on[handler]).toHaveBeenCalledWith(...args);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("marks More when the open page is one of those behind it", async () => {
    await bar({ activeSection: "Configure" });
    expect(screen.getByRole("button", { name: "More" })).toHaveAttribute("aria-current", "page");
  });

  it("leaves out what is not there: the simple view when it is off, Logout without a login", async () => {
    await bar({ simpleView: false, currentUser: { username: "local", role: "admin" } });
    const more = openMore();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    await Promise.resolve();
    expect(more.queryByRole("link", { name: "Simple view" })).toBeNull();
    expect(more.queryByRole("button", { name: "Logout" })).toBeNull();
  });

  it("closes the sheet when the window becomes wide", async () => {
    const { phone } = await bar();
    openMore();
    phone.resize(false);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: /^Settings/ })).toBeInTheDocument();
  });
});
