import { act, cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BarContext } from "../context";
import { oldNumbers, useOldNumbers } from "../offline";
import Mail from "../pages/Mail";
import { useLoad } from "../pages/useLoad";
import Morning, { MorningList } from "../parts/Morning";
import Often from "../parts/Often";
import type { Source } from "../types";
import { seen } from "../seen";
import { serve, show } from "./helpers";

beforeEach(() => localStorage.setItem("havn_simple_locale", "nb"));
afterEach(() => {
  cleanup();
  oldNumbers(null);
  vi.unstubAllGlobals();
  localStorage.clear();
});

const WISH = { mail: true, by_itself: true, on: null, last: "roar@example.no" };

function Bar({ close }: { close: (said?: unknown) => void }) {
  const [bar, setBar] = useState<HTMLElement | null>(null);
  return (
    <BarContext.Provider value={bar}>
      {bar && <Morning slug="losses" close={close} />}
      <div ref={setBar} />
    </BarContext.Provider>
  );
}

describe("an answer by e-mail every morning", () => {
  it("is asked for with one press, to where the last one went", async () => {
    const calls = serve((at) => ({ body: at.startsWith("PUT") ? { ...WISH, on: { to: "roar@example.no", sent: null, problem: null } } : WISH }));
    const close = vi.fn();
    show(<Bar close={close} />);
    expect(await screen.findByLabelText("Send svaret hver morgen til")).toHaveValue("roar@example.no");
    await userEvent.click(screen.getByRole("button", { name: "Send hver morgen" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    expect(calls[calls.length - 1]).toEqual({ at: "PUT /simple/answers/losses/morning?locale=nb", body: { to: "roar@example.no" } });
    expect(String(close.mock.calls[0][0])).toContain("roar@example.no");
  });

  it("shows him what it looks like at once, and keeps nothing for that", async () => {
    const calls = serve((at) => ({ body: at.startsWith("POST") ? { to: "roar@example.no" } : WISH }));
    const close = vi.fn();
    show(<Bar close={close} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send meg den nå" }));
    expect(await screen.findByText(/Slik ser den ut om morgenen/)).toBeInTheDocument();
    expect(calls[calls.length - 1]).toEqual({ at: "POST /simple/answers/losses/morning/now?locale=nb", body: { to: "roar@example.no" } });
    expect(close).not.toHaveBeenCalled();
  });

  it("leads to the form where no mail account is set, and offers nothing that would fail", async () => {
    serve(() => ({ body: { ...WISH, mail: false } }));
    show(<Bar close={vi.fn()} />);
    expect(await screen.findByRole("link", { name: "Sett opp e-post" })).toHaveAttribute("href", "/simple/mail");
    expect(screen.queryByRole("button", { name: "Send hver morgen" })).toBeNull();
  });

  it("is stopped from the settings", async () => {
    const calls = serve((at) => ({ body: at.startsWith("GET") ? { mail: [{ slug: "losses", title: "Taper", to: "roar@example.no" }] } : {} }));
    show(<MorningList />);
    await userEvent.click(await screen.findByRole("button", { name: "E-post hver morgen" }));
    await userEvent.click(screen.getByRole("button", { name: /Taper/ }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Taper" })).toBeNull());
    expect(calls[calls.length - 1].at).toBe("DELETE /simple/answers/losses/morning");
  });
});

describe("the mail account", () => {
  it("is set up with an address and a password, and says so when the trial has gone", async () => {
    const calls = serve((at) => ({ body: at.startsWith("PUT") ? { set_up: true, kind: "gmail", address: "roar@example.no" } : { set_up: false } }));
    show(<Mail />);
    await userEvent.type(await screen.findByLabelText("E-postadresse"), "roar@example.no");
    await userEvent.type(screen.getByLabelText("App-passord"), "abcd efgh");
    expect(screen.queryByLabelText("E-postserver")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Send en prøve og lagre" }));
    expect(await screen.findByText("Det virker. En prøve er sendt til roar@example.no.")).toBeInTheDocument();
    expect(calls[calls.length - 1]).toEqual({ at: "PUT /simple/settings/mail?locale=nb", body: { kind: "gmail", address: "roar@example.no", password: "abcd efgh" } });
  });

  it("says in plain words what went wrong, and keeps what was typed", async () => {
    serve((at) => (at.startsWith("PUT") ? { status: 502, body: { detail: "The mail server did not take the address and the password" } } : { body: { set_up: false } }));
    show(<Mail />);
    await userEvent.selectOptions(await screen.findByLabelText("Hva slags konto"), "En annen");
    await userEvent.type(screen.getByLabelText("E-postserver"), "smtp.example.no");
    await userEvent.type(screen.getByLabelText("E-postadresse"), "roar@example.no");
    await userEvent.type(screen.getByLabelText("Passord"), "feil");
    await userEvent.click(screen.getByRole("button", { name: "Send en prøve og lagre" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("godtok ikke adressen og passordet");
    expect(screen.getByLabelText("E-postadresse")).toHaveValue("roar@example.no");
  });
});

describe("when a source is loaded", () => {
  const source = (often: Source["often"]) => ({ name: "shop", label: "Butikken", often }) as unknown as Source;

  it("is changed where it stands, and says which sources follow", async () => {
    const calls = serve(() => ({ body: {} }));
    const saved = vi.fn();
    show(<Often source={source({ selected: "daily", next: null, with: ["Regnskapet"] })} can saved={saved} />);
    await userEvent.selectOptions(screen.getByLabelText(/Butikken/), "weekly");
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(calls[0]).toEqual({ at: "PUT /simple/sources/shop/often", body: { selected: "weekly" } });
    expect(screen.getByRole("status")).toHaveTextContent("Regnskapet");
  });

  it("is only told to somebody who may not change it", () => {
    show(<Often source={source({ selected: "daily", next: null, with: [] })} can={false} saved={vi.fn()} />);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText(/kl. 06.00/)).toBeInTheDocument();
  });
});

describe("without network", () => {
  function Page() {
    const { data, reload } = useLoad<{ n: number }>(async () => (await fetch("/api/x")).json(), [], () => "x");
    const old = useOldNumbers();
    return (
      <p onClick={reload}>
        {data?.n} {old ? "gamle" : "nye"}
      </p>
    );
  }

  it("the last numbers stay, and say from when, until the network is back", async () => {
    let gone = true;
    serve(() => (gone ? new TypeError("Failed to fetch") : { body: { n: 8 } }));
    seen.put("x", { n: 7 });
    show(<Page />);
    expect(await screen.findByText("7 gamle")).toBeInTheDocument();
    gone = false;
    await act(async () => screen.getByText("7 gamle").click());
    expect(await screen.findByText("8 nye")).toBeInTheDocument();
  });
});
