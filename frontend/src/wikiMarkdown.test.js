import { describe, it, expect } from "vitest";
import { renderMarkdown, headingId } from "./wikiMarkdown";

function render(md) {
  const div = document.createElement("div");
  div.innerHTML = renderMarkdown(md);
  return div;
}

describe("renderMarkdown", () => {
  it("joins the wrapped lines of a paragraph and of a list item", () => {
    const el = render("One line\nand the next.\n\n- first item\n  goes on\n- second\n");
    expect(el.querySelectorAll("p")).toHaveLength(1);
    expect(el.querySelectorAll("br")).toHaveLength(0);
    const items = [...el.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toEqual(["first item\ngoes on", "second"]);
  });

  it("nests lists and keeps code blocks inside their item", () => {
    const el = render("1. Do this:\n\n    ```sql\n    SELECT 1\n    ```\n\n2. Then:\n    - a\n    - b\n");
    expect(el.querySelectorAll("ol")).toHaveLength(1);
    expect(el.querySelectorAll("ol > li")).toHaveLength(2);
    expect(el.querySelector("ol > li pre").textContent).toBe("SELECT 1");
    expect(el.querySelectorAll("ol > li ul > li")).toHaveLength(2);
  });

  it("keeps pipes and empty cells in a table", () => {
    const el = render("| Key | Values |\n|---|---|\n| `a|b` | x\\|y |\n| | none |\n");
    const rows = [...el.querySelectorAll("tr")].map((tr) => [...tr.children].map((c) => c.textContent));
    expect(rows).toEqual([["Key", "Values"], ["a|b", "x|y"], ["", "none"]]);
  });

  it("escapes markup and leaves code spans alone", () => {
    const el = render("Use <id> and `**not bold** <b>`.");
    expect(el.textContent).toBe("Use <id> and **not bold** <b>.");
    expect(el.querySelector("b, strong")).toBeNull();
  });

  it("points links at pages and headings of the wiki", () => {
    const el = render("[a](transforms.md#selecting-models) [b](#here) [c](https://example.com)");
    const [page, here, external] = el.querySelectorAll("a");
    expect(page.dataset.wikiSlug).toBe("transforms");
    expect(page.dataset.wikiAnchor).toBe("selecting-models");
    expect(here.dataset.wikiAnchor).toBe("here");
    expect(external.target).toBe("_blank");
  });

  it("gives headings the ids of the website, numbered when they repeat", () => {
    expect(headingId("`havn ls` -- list, don't build")).toBe("havn-ls-list-dont-build");
    const el = render("## Limits\n\n## Limits\n");
    expect([...el.querySelectorAll("h2")].map((h) => h.id)).toEqual(["wiki-limits", "wiki-limits_1"]);
  });

  it("renders a note box", () => {
    const el = render('!!! note "Read this"\n    First.\n\n    Second.\n\nAfter.');
    expect(el.querySelector("div > div").textContent).toBe("Read thisFirst.Second.");
  });
});
