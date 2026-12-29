import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BrandContext, dressed } from "../charts/brand";
import { colorsOf, stepColors, withUnits, unitsNote } from "../charts/style";
import { hasBackground, themed } from "../simple/themes";
import ThemePanel from "../simple/parts/ThemePanel";
import { LocaleContext } from "../simple/context";
import ColorField, { hexOf } from "./ColorField";
import CompanyBrand, { forgetLooks } from "./CompanyBrand";
import LooksPanel from "./LooksPanel";

const NORDLYS = { id: "nordlys", name: "Nordlys", colors: ["#12355b", "#e4572e", "#8a95a5"], palette: ["#12355b", "#e4572e", "#8a95a5", "#59728c", "#eb8a6b", "#aeb5c0", "#0b2038", "#90a0b0"], amounts: "thousand" as const, font: "Brandon Grotesque" };
const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../api", async (real) => ({ ...(await real<object>()), request: api.request }));

const sent = () => api.request.mock.calls.filter(([, o]) => o?.method).map(([path, o]) => [o.method, path, o.body && JSON.parse(o.body)]);

beforeEach(() => {
  forgetLooks();
  api.request.mockReset();
  api.request.mockResolvedValue({ company: "nordlys", looks: [NORDLYS], can: { save: true, company: true } });
});
afterEach(cleanup);

describe("a colour is chosen", () => {
  it("from those of the look first, or by its code, and the same one can be chosen again", async () => {
    const user = userEvent.setup();
    const chosen = vi.fn();
    render(
      <BrandContext.Provider value={NORDLYS}>
        <ColorField aria-label="Revenue" value="#12355b" onChange={chosen} />
      </BrandContext.Provider>,
    );
    await user.click(screen.getByLabelText("Revenue"));
    const box = screen.getByRole("dialog", { name: "Revenue" });
    expect([...box.querySelectorAll(".hv-chip")].map((c) => c.getAttribute("aria-label"))).toEqual(NORDLYS.colors);
    await user.click(screen.getByRole("button", { name: "#12355b" }));
    expect(chosen).toHaveBeenLastCalledWith("#12355b");
    await user.click(screen.getByLabelText("Revenue"));
    const code = screen.getByLabelText("Colour code");
    await user.clear(code);
    await user.type(code, "E45{Enter}");
    expect(chosen).toHaveBeenLastCalledWith("#ee4455");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes on Escape without closing what it stands in", async () => {
    const user = userEvent.setup();
    const outside = vi.fn();
    render(
      <div onKeyDown={outside}>
        <ColorField aria-label="Text" value="#000000" onChange={() => {}} />
      </div>,
    );
    await user.click(screen.getByLabelText("Text"));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(outside).not.toHaveBeenCalledWith(expect.objectContaining({ key: "Escape" }));
  });

  it("reads a code with and without its sign, and nothing else", () => {
    expect([hexOf("#12355B"), hexOf("abc"), hexOf("red"), hexOf("#12")]).toEqual(["#12355b", "#aabbcc", null, null]);
  });
});

describe("the colours of the look", () => {
  it("are those of a chart nobody has coloured, and only those", () => {
    const names = ["Work clothes", "Power tools", "Fixings"];
    expect([...colorsOf(dressed({}, NORDLYS)!, new Map(), names).values()]).toEqual(NORDLYS.colors);
    const own = dressed({ seriesColors: { Fixings: "#00ff00" } }, NORDLYS)!;
    expect(colorsOf(own, new Map(), names).get("Fixings")).toBe("#00ff00");
    expect(dressed({ palette: "colorblind" }, NORDLYS)).toEqual({ palette: "colorblind" });
    expect(dressed({}, null)).toEqual({});
  });

  it("draw what adds and what takes away in a waterfall, until those are chosen", () => {
    expect(stepColors(dressed({}, NORDLYS)!)).toMatchObject({ up: "#12355b", down: "#e4572e" });
    expect(stepColors({ stepColors: { down: "#ff0000" } }).down).toBe("#ff0000");
  });

  it("say that the numbers are in thousands beside the title", () => {
    expect(unitsNote(withUnits({ amounts: "thousand" }), "Revenue")).toBe("in thousands");
    expect(unitsNote(withUnits({ amounts: "whole" }), "Revenue")).toBeNull();
  });
});

describe("a page that stands on a look", () => {
  it("has its font, and its background with text that can be read there", () => {
    expect(String(themed({ base: { font: "Brandon Grotesque", fallback: "serif" } })?.fontFamily)).toMatch(/^"Brandon Grotesque", .*serif$/);
    const dark = themed({ base: { background: "#12355b", text: "#1a1a1a" } })!;
    expect(dark.background).toBe("#12355b");
    expect(dark.color).toBe("#ffffff");
    expect(themed({ base: { background: "#f3ebdd", text: "#3a2a1a" } })!.color).toBe("#3a2a1a");
    expect(hasBackground({ base: { background: "#f3ebdd" } })).toBe(true);
    expect(hasBackground({ base: { colors: ["#12355b"] } })).toBe(false);
  });
});

describe("the settings", () => {
  it("read a theme file, name what was left out and save it for the company", async () => {
    const user = userEvent.setup();
    api.request.mockImplementation((path: string, o?: { method?: string }) =>
      Promise.resolve(
        path.startsWith("/simple/looks/read")
          ? { look: { name: "From the file", colors: ["#12355b"], palette: [] }, left_out: ["visualStyles.*"] }
          : { company: null, looks: o?.method ? [NORDLYS] : [], can: { save: true, company: true } },
      ),
    );
    render(<LooksPanel locale="en" />);
    const file = await screen.findByLabelText("Read a Power BI theme file");
    fireEvent.change(file, { target: { files: [Object.assign(new File(["{}"], "theme.json"), { text: () => Promise.resolve("{}") })] } });
    expect(await screen.findByText(/visualStyles\.\*/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Amounts"), "thousand");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent().pop()).toEqual(["PUT", "/simple/looks?locale=en", { look: { name: "From the file", colors: ["#12355b"], amounts: "thousand" }, id: null, company: true }]));
    expect(await screen.findByText("Nordlys")).toBeInTheDocument();
  });

  it("let a reader see the look and change nothing", async () => {
    api.request.mockResolvedValue({ company: "nordlys", looks: [NORDLYS], can: { save: false, company: false } });
    render(<LooksPanel locale="en" />);
    expect(await screen.findByText("Nordlys")).toBeInTheDocument();
    expect(screen.queryAllByRole("button")).toEqual([]);
  });
});

describe("a dashboard", () => {
  it("chooses the company's, another, havn's or its own, and never sends back what the server worked out", async () => {
    const user = userEvent.setup();
    const change = vi.fn();
    render(
      <CompanyBrand>
        <LocaleContext.Provider value="en">
          <ThemePanel theme={{ background: "#ffffff", base: NORDLYS }} change={change} />
        </LocaleContext.Provider>
      </CompanyBrand>,
    );
    await screen.findByRole("option", { name: "The company's: Nordlys" });
    await user.selectOptions(screen.getByLabelText("Theme"), "none");
    expect(change).toHaveBeenLastCalledWith({ look: "none" });
    await user.click(screen.getByRole("button", { name: "Own colours" }));
    await user.click(screen.getByRole("button", { name: "Remove colour 3" }));
    expect(change).toHaveBeenLastCalledWith({ background: "#ffffff", colors: ["#12355b", "#e4572e"] });
  });
});
