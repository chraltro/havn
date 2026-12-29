import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import Note from "./Note";

const html = (text: string) => render(<Note text={text} />).container.firstElementChild!;

describe("a note", () => {
  it("has headings, lists, links, bold and code", () => {
    const note = html("# Status\n\nSales are **up** and `net`.\n- one\n- two\n\n1. first\n2. second\n[more](https://example.com)");
    expect(note.querySelector("h3")!.textContent).toBe("Status");
    expect(note.querySelector("strong")!.textContent).toBe("up");
    expect(note.querySelector("code")!.textContent).toBe("net");
    expect([...note.querySelectorAll("ul li")].map((x) => x.textContent)).toEqual(["one", "two"]);
    expect([...note.querySelectorAll("ol li")].map((x) => x.textContent)).toEqual(["first", "second"]);
    expect(note.querySelector("a")!.getAttribute("href")).toBe("https://example.com");
    expect(note.textContent).not.toMatch(/[#*`]/);
  });

  it("is written in the size, the place and the colour it was given", () => {
    const { container } = render(<Note text="Goals" look={{ noteSize: "huge", noteAlign: "center", noteColor: "#e4572e" }} />);
    expect(container.firstElementChild).toHaveStyle({ fontSize: "2.3em", textAlign: "center", color: "#e4572e" });
    expect(render(<Note text="Goals" look={{ noteSize: "x", noteAlign: "url(x)" }} />).container.firstElementChild!.getAttribute("style")).toBeFalsy();
  });

  it("leaves text alone that only looks like it, and leads to no script", () => {
    expect(html("2 * 3 * 4 = 24").textContent).toBe("2 * 3 * 4 = 24");
    expect(html("[click](javascript:alert(1))").querySelector("a")).toBeNull();
    expect(html("[click](//evil.example)").querySelector("a")).toBeNull();
    expect(html("<b>x</b>").querySelector("b")).toBeNull();
  });
});
