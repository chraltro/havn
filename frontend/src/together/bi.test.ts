import { afterEach, describe, expect, it, vi } from "vitest";
import { copyText } from "../clipboard";
import { biState, downloadBiFile, openable, powerBiPath, tableauPath, type BiConnection } from "./bi";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const on = { enabled: true, host: "h", port: 5433, database: "havn", encrypted: true, tls: "required" as const, local_only: false };
const connection = (postgres: BiConnection["postgres"]): BiConnection => ({ username: "u", postgres, odata: { url: "http://h/odata/" } });

describe("what stands in the way of a BI tool", () => {
  it("is one thing at a time, the hardest stop first", () => {
    expect(biState(connection(on))).toBe("ready");
    expect(biState(connection({ enabled: false }))).toBe("off");
    expect(biState(connection({ ...on, encrypted: false, local_only: true }))).toBe("local");
    expect(biState(connection({ ...on, encrypted: false, tls: "off" }))).toBe("open");
    // Behind a proxy that encrypts, the server reports the connection as encrypted.
    expect(biState(connection({ ...on, tls: "proxy" }))).toBe("ready");
  });
});

describe("the tables a BI tool can open", () => {
  it("leaves out havn's own tables and the catalog, and puts finished models first", () => {
    const names = openable([
      { schema: "landing", name: "b" },
      { schema: "_havn", name: "users" },
      { schema: "_havn_branch", name: "x" },
      { schema: "information_schema", name: "tables" },
      { schema: "other.main", name: "ducklake_column" },
      { schema: "silver", name: "a" },
      { schema: "marts", name: "z" },
      { schema: "gold", name: "b" },
      { schema: "gold", name: "a" },
    ]).map((t) => `${t.schema}.${t.name}`);
    expect(names).toEqual(["gold.a", "gold.b", "silver.a", "landing.b", "marts.z"]);
  });

  it("asks for a file by table, with names that need escaping kept whole", () => {
    expect(powerBiPath()).toBe("/bi/powerbi.pbids?mode=DirectQuery");
    expect(powerBiPath("Import")).toBe("/bi/powerbi.pbids?mode=Import");
    expect(tableauPath("gold", "år & måned")).toBe("/bi/tableau.tds?schema=gold&table=%C3%A5r+%26+m%C3%A5ned");
  });
});

describe("fetching a file", () => {
  const saving = () => {
    const saved: string[] = [];
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    return saved;
  };

  it("saves it under the server's name, or the given one when the server names none", async () => {
    const saved = saving();
    const fetched = vi.fn(async () => new Response("x", { headers: { "Content-Disposition": 'attachment; filename="host.pbids"' } }));
    vi.stubGlobal("fetch", fetched);
    await downloadBiFile("/bi/powerbi.pbids?mode=Import", "havn.pbids");
    expect(fetched).toHaveBeenCalledWith("/api/bi/powerbi.pbids?mode=Import", expect.anything());
    vi.stubGlobal("fetch", vi.fn(async () => new Response("x")));
    await downloadBiFile("/bi/powerbi.pbids", "havn.pbids");
    expect(saved).toEqual(["host.pbids", "havn.pbids"]);
  });

  it("fails with the server's own words and saves nothing", async () => {
    const saved = saving();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "No table gold.x" }), { status: 404 })));
    await expect(downloadBiFile("/bi/tableau.tds?schema=gold&table=x", "x.tds")).rejects.toThrow("No table gold.x");
    expect(saved).toEqual([]);
  });
});

describe("copying", () => {
  it("copies where there is a clipboard", async () => {
    const writeText = vi.fn(async () => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    expect(await copyText("abc")).toBe(true);
    expect(writeText).toHaveBeenCalledWith("abc");
  });

  it("copies the old way on a page without a clipboard, or where it is refused", async () => {
    const copied: string[] = [];
    const doc = document as unknown as { execCommand?: unknown };
    doc.execCommand = () => copied.push((document.activeElement as HTMLTextAreaElement).value) > 0;
    const button = document.body.appendChild(document.createElement("button"));
    button.focus();
    vi.stubGlobal("navigator", {});
    expect(await copyText("abc")).toBe(true);
    vi.stubGlobal("navigator", { clipboard: { writeText: () => Promise.reject(new Error("no")) } });
    expect(await copyText("def")).toBe(true);
    expect(copied).toEqual(["abc", "def"]);
    expect(document.querySelector("textarea")).toBeNull();
    expect(document.activeElement).toBe(button);
    button.remove();
    delete doc.execCommand;
  });

  it("selects the text for the reader's own keys where there is none", async () => {
    vi.stubGlobal("navigator", {});
    const input = document.createElement("input");
    input.value = "abc";
    document.body.appendChild(input);
    expect(await copyText("abc", input)).toBe(false);
    expect(input.selectionEnd).toBe(3);
    input.remove();
  });
});
