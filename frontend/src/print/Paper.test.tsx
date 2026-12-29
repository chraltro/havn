import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { usePaper, type Board } from "./Paper";

const place = { x: 1, y: 1, w: 24, h: 4 };
const board = (over: Partial<Board> = {}): Board => ({
  title: "Management",
  said: ["2026", "Region: North"],
  foot: ["Checked by Jonas on 29 Dec 2026."],
  pages: [{ id: "a", name: "Sales", cells: [{ id: "1", place, body: <p>17,413</p> }] }],
  ...over,
});
function Page({ of }: { of: Board | null }) {
  const [paper, print] = usePaper("en", () => of);
  return (
    <main>
      {paper}
      <button onClick={print}>Print it</button>
    </main>
  );
}

afterEach(() => vi.restoreAllMocks());

describe("a dashboard for paper", () => {
  it("opens with Ctrl and P, with what the numbers are of on the sheet", () => {
    render(<Page of={board()} />);
    const pressed = fireEvent.keyDown(window, { key: "p", ctrlKey: true });
    expect(pressed).toBe(false);
    const sheet = document.querySelector<HTMLElement>(".hv-sheet")!;
    expect(sheet.textContent).toContain("Management");
    expect(sheet.textContent).toMatch(/2026\. Region: North\. Printed /);
    expect(sheet.textContent).toContain("17,413");
    expect(sheet.textContent).toContain("Checked by Jonas");
    expect(sheet.querySelectorAll("button, input, select")).toHaveLength(0);
    expect((screen.getByLabelText("Fit on one page") as HTMLInputElement).checked).toBe(true);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("prints the same sheets when the browser is asked from its own menu", () => {
    render(<Page of={board()} />);
    act(() => void window.dispatchEvent(new Event("beforeprint")));
    expect(document.querySelectorAll(".hv-sheet")).toHaveLength(1);
    act(() => void window.dispatchEvent(new Event("afterprint")));
    expect(document.querySelectorAll(".hv-sheet")).toHaveLength(0);
  });

  it("leaves a page without a dashboard to the browser", () => {
    render(<Page of={null} />);
    expect(fireEvent.keyDown(window, { key: "p", ctrlKey: true })).toBe(true);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("has a sheet for every tab, or for the open one", () => {
    const pages = ["Sales", "Costs"].map((name) => ({ id: name, name, cells: [{ id: name, place, body: <p>{name}</p> }] }));
    render(<Page of={board({ pages, open: "Costs" })} />);
    fireEvent.click(screen.getByText("Print it"));
    expect(document.querySelectorAll(".hv-sheet")).toHaveLength(2);
    fireEvent.click(screen.getByLabelText("Only “Costs”"));
    const [only, ...more] = document.querySelectorAll<HTMLElement>(".hv-sheet");
    expect(more).toHaveLength(0);
    expect(within(only).getByRole("heading").textContent).toBe("Management: Costs");
  });

  it("waits for the numbers of a tab nobody has opened, and leaves it out where the browser cannot wait", () => {
    const pages = ["Sales", "Costs"].map((name) => ({ id: name, name, cells: [{ id: name, place, body: <p>{name}</p>, waiting: name === "Costs" }] }));
    const of = (waiting: boolean) => board({ open: "Sales", pages: [pages[0], { ...pages[1], cells: [{ ...pages[1].cells[0], waiting }] }] });
    const { rerender } = render(<Page of={of(true)} />);
    act(() => void window.dispatchEvent(new Event("beforeprint")));
    expect([...document.querySelectorAll(".hv-sheet h1")].map((h) => h.textContent)).toEqual(["Management: Sales"]);
    act(() => void window.dispatchEvent(new Event("afterprint")));
    fireEvent.click(screen.getByText("Print it"));
    expect(screen.getByRole("button", { name: "Waiting for the numbers" })).toBeDisabled();
    rerender(<Page of={of(false)} />);
    expect(screen.getByRole("button", { name: "Print or save as PDF" })).toBeEnabled();
  });
});
