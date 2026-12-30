import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType } from "react";
import ShowSomebody from "./ShowSomebody";
import SharedBody from "./SharedBody";
import Links from "./Links";
import Share from "./Share";
import { qrCode } from "../../simple/qr";
import { matchRoute } from "../../simple/route";
import type { Shared } from "../../simple/shared";
import type { SentLink, ShareCopy } from "../../simple/types";
import MessageStep from "../../simple/steps/MessageStep";
import { fixtures, serve, show } from "../../simple/test/helpers";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const link: SentLink = {
  kind: "answer", id: "s1", about: "revenue", title: "Omsetning", token_hint: "wxyz", names: false, created_by: "kari",
  created_at: "2026-12-10T06:00:00+00:00", expires_at: "2027-01-09T06:00:00+00:00", view_count: 3, can_revoke: true,
};
const copy = (names: boolean): ShareCopy => ({
  title: "Omsetning for Fjord",
  sharing: { enabled: true, days: [7, 30, 90] },
  may: true,
  administrators: "",
  copy: {
    kind: "answer", title: "Omsetning for Fjord", caveat: null, explanation: null, headline: null, chart: null, updated_at: null,
    table: { columns: [{ name: "customer_name", type: "VARCHAR" }], rows: [[names ? "Fjord" : "***"]], row_count: 1, truncated: false },
  },
  hidden: names ? [] : ["Aasen", "Bakke", "Fjord", "Haugen"],
  written: names ? [] : [{ text: "Omsetning for Fjord", names: ["Fjord"] }],
  links: [],
});

describe("sending something to a person without a login", () => {
  it("shows what the reader gets first, and lets the sender choose the names", async () => {
    const calls = serve((at) => ({ body: at.startsWith("POST") ? { path: "/r/key-wxyz", url: null, id: "s1" } : copy(at.includes("names=true")) }));
    const user = userEvent.setup();
    show(<Share kind="answer" about="revenue" />);
    expect(await screen.findByRole("heading", { level: 1, name: "Del «Omsetning for Fjord»" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText("Nå står disse som stjerner: Aasen, Bakke, Fjord og 1 til.")).toBeInTheDocument();
    expect(screen.getByText(/Fjord står i noe som er skrevet/)).toBeInTheDocument();
    expect(document.querySelector(".sv-inside")).toHaveTextContent("***");
    await user.click(screen.getByRole("checkbox", { name: /Vis navnene/ }));
    await waitFor(() => expect(document.querySelector(".sv-inside table")).toHaveTextContent("Fjord"));
    await user.selectOptions(screen.getByLabelText("Lenken virker i"), "7");
    await user.click(screen.getByRole("button", { name: "Lag en lenke" }));
    expect(await screen.findByLabelText("Ny lenke")).toHaveValue(`${window.location.origin}/r/key-wxyz`);
    expect(screen.getByRole("img", { name: "QR-kode til lenken" })).toBeInTheDocument();
    expect(calls.find((c) => c.at.startsWith("POST"))!.body).toEqual({ days: 7, names: true, sent_to: "", frozen: false });
  });

  const plain = { ...copy(true), title: "Omsetning", hidden: [], written: [] };

  it("says who will see it before the link is made, and uses the same link the next time", async () => {
    const calls = serve((at) => ({ body: at.startsWith("POST") ? { path: "/r/key-wxyz", url: null, id: "s1" } : plain }));
    const sent: unknown[] = [];
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { share: async (what: unknown) => void sent.push(what) }));
    const said = vi.fn();
    const user = userEvent.setup();
    show(<ShowSomebody kind="answer" about="revenue" title="Omsetning" say={said} />);
    await user.click(screen.getByRole("button", { name: "Vis til noen" }));
    await waitFor(() => expect(said.mock.lastCall![0]).toBeTruthy());
    const first = show(<>{said.mock.lastCall![0]}</>);
    expect(first.container).toHaveTextContent("Alle som får lenken, kan se tallene til");
    expect(calls.some((c) => c.at.startsWith("POST"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Send lenken" }));
    first.unmount();
    await waitFor(() => expect(sent).toEqual([{ title: "Omsetning", url: `${window.location.origin}/r/key-wxyz` }]));
    expect(calls.find((c) => c.at.startsWith("POST"))!.body).toEqual({ days: 30, names: false });
    const { container } = show(<>{said.mock.lastCall![0]}</>);
    expect(container).toHaveTextContent("Lenken er klar, og virker til");
    // The one to press now is the only green one.
    expect([...document.querySelectorAll(".sv-btn-primary")].map((b) => b.textContent)).toEqual(["Send"]);
    // The sender's own look does not count as one of theirs.
    expect(screen.getByRole("link", { name: "Se det de ser" })).toHaveAttribute("href", `${window.location.origin}/r/key-wxyz#own`);
    expect(screen.getByRole("link", { name: "Dager og navn" })).toHaveAttribute("href", "/simple/share?answer=revenue");
    await user.click(screen.getByRole("button", { name: "Vis til noen" }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(calls.filter((c) => c.at.startsWith("POST"))).toHaveLength(1);
  });

  it("asks first when there are names somebody has to decide about, or somebody else makes the link", async () => {
    for (const found of [copy(false), { ...plain, may: false, administrators: "Kari Nordmann" }]) {
      const calls = serve(() => ({ body: found }));
      const { unmount } = show(<ShowSomebody kind="answer" about="revenue" title="Omsetning" say={vi.fn()} />);
      await userEvent.click(screen.getByRole("button", { name: "Vis til noen" }));
      await waitFor(() => expect(window.location.search).toBe("?answer=revenue"));
      expect(calls.some((c) => c.at.startsWith("POST"))).toBe(false);
      window.history.replaceState(null, "", "/");
      unmount();
    }
  });

  it("asks an administrator for whoever may not make a link", async () => {
    const calls = serve((at) => ({ body: at.startsWith("POST") ? {} : { ...copy(false), may: false, administrators: "Kari Nordmann" } }));
    const user = userEvent.setup();
    show(<Share kind="dashboard" about="d1" />);
    expect(await screen.findByText("En administrator lager lenken: Kari Nordmann.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Be om en lenke" }));
    expect(await screen.findByText(/Forespørselen er sendt/)).toBeInTheDocument();
    expect(calls.some((c) => c.at.startsWith("POST /simple/share/dashboard/d1/ask"))).toBe(true);
  });

  it("lists every link in one place, with a way to take it back", async () => {
    const calls = serve((at) => ({ body: at.startsWith("DELETE") ? {} : { links: [link, { ...link, id: "s2", kind: "report", about: "m1", title: "Møterapport", token_hint: "abcd", can_revoke: false }] } }));
    const user = userEvent.setup();
    show(<Links />);
    expect(await screen.findByRole("link", { name: "Omsetning" })).toHaveAttribute("href", "/simple/a/revenue");
    expect(screen.getByRole("link", { name: "Møterapport" })).toHaveAttribute("href", "/simple/reports/m1");
    await user.click(screen.getByRole("button"));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Omsetning" })).toBeNull());
    expect(calls.map((c) => c.at)).toContain("DELETE /simple/links/answer/s1");
  });

  it("says who made a link, and to an administrator who has opened what", async () => {
    serve(() => ({
      body: {
        links: [{ ...link, made_by: "Kari Nordmann" }],
        opened: [{ kind: "dashboard", about: "d1", title: "Oversikt", people: [{ name: "Ola", at: "2026-01-02T10:00:00+01:00" }, { name: "Per", at: "2026-01-01T10:00:00+01:00" }] }],
      },
    }));
    show(<Links />);
    expect(await screen.findByText(/Laget av Kari Nordmann/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Oversikt" })).toHaveAttribute("href", "/simple/d/d1");
    expect(screen.getByText(/^Ola .*, Per /)).toBeInTheDocument();
  });

  it("tells the reader that the numbers are old before the numbers", () => {
    const kept = { ...copy(true).copy, kept_from: "2026-12-10" };
    const { unmount } = show(<SharedBody page={{ ...kept, moved: true } as Shared} />);
    const old = screen.getByText(/De har endret seg siden/);
    expect(old.compareDocumentPosition(screen.getByRole("table")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    unmount();
    show(<SharedBody page={kept as Shared} />);
    expect(screen.queryByText(/De har endret seg siden/)).toBeNull();
    expect(screen.getByText(/og endrer seg ikke/)).toBeInTheDocument();
  });

  it("has a page for each kind", () => {
    expect(matchRoute("/simple/share", "?dashboard=d1")).toEqual({ page: "share", kind: "dashboard", about: "d1" });
    expect(matchRoute("/simple/share")).toEqual({ page: "missing" });
    expect(matchRoute("/simple/links")).toEqual({ page: "links" });
  });
});

describe("the QR code", () => {
  // Read back with a decoder when it was written.
  it("draws the text it is given", () => {
    const code = qrCode("https://havn.example.no/r/abc")!;
    expect(code).toHaveLength(29);
    const rows = code.map((row) => parseInt(row.map(Number).join(""), 2).toString(16));
    expect(rows).toEqual(
      [
        "1fc03f7f 10470841 175b535d 175f1e5d 1755ef5d 1056f841 1fd5557f 10a300 17c06a7c 142d32d1",
        "11410d40 11ae55ea 147f1c0c 1835eff1 5eaf80c 170ca132 f736a2c 5b23775 176804f4 c075092",
        "97d19f7 16e71f 1fc9ff5c 1054a710 175369f5 175f360c 17598ffe 1046519a 1fdf0604",
      ].join(" ").split(" "),
    );
  });

  it("gives up on a text that is too long", () => {
    expect(qrCode("x".repeat(213))).toHaveLength(57);
    expect(qrCode("x".repeat(214))).toBeNull();
  });
});

describe("an answer that was saved just now", () => {
  it("lets him show it to somebody at once, where links are on", () => {
    const { step, session } = structuredClone(fixtures.question_done);
    const Step = MessageStep as ComponentType<any>;
    show(<Step step={{ ...step, props: { ...step.props, show: { about: "revenue", title: "Omsetning" } } }} session={session} sending={false} send={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Vis til noen" })).toBeInTheDocument();
  });
});
