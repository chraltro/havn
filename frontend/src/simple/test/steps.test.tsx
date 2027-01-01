import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { STEPS } from "../steps";
import type { Step } from "../types";
import type { Answered, Send } from "../useWizard";
import { fixtures, makeStep, payload, serve, show } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const session = payload("goal").session;

function open(step: Step, over: Record<string, unknown> = {}) {
  const send = vi.fn();
  const cancel = vi.fn();
  // The hook reads a form when it sends, so what is compared here is what it would read.
  const answer: Send = (action, values, text) => {
    const read = typeof values === "function" ? (values as () => Answered)() : { values, text };
    send(action, read.values ?? {}, read.text ?? null);
  };
  const Step = STEPS[step.component];
  const ui = (more = {}) => (
    <Step step={step} session={session} sending={false} fieldErrors={{}} send={answer} cancel={cancel} {...over} {...more} />
  );
  const { rerender, unmount } = show(ui());
  return { user: userEvent.setup(), send, cancel, unmount, again: (more: object) => rerender(ui(more)) };
}
const recorded = (name: string) => payload(name).step;
const button = (name: string | RegExp) => screen.getByRole("button", { name });

describe("findings", () => {
  const table = { columns: [{ name: "By", type: "VARCHAR" }, { name: "Andel (%)", type: "DOUBLE" }], rows: [["Oslo", 41.6]], row_count: 1, truncated: false };
  const items = [
    { text: "Oslo står for 41,6 % av omsetningen.", question: "Omsetning per by", table },
    { text: "Bergen har ikke kjøpt noe siden mai.", question: "Omsetning i Bergen", table: null },
  ];
  const act = (id: string, label: string, kind: "primary" | "secondary" | "quiet" = "secondary") => ({ id, label, kind });
  const first = { asked: "Hvem kjøper mest?", items, said: null };
  const step = {
    ...makeStep("findings", { turns: [first], kept: false, about: null }),
    actions: [{ ...act("home", "Gå til forsiden"), href: "/simple" }, act("save", "Lagre svaret", "primary"), act("wrong", "Spør videre")],
    free_text: { enabled: true, placeholder: "Hvorfor er det slik …" },
  } as Step;

  it("are asked on in the field under them, with the button beside it or Enter", async () => {
    const { user, send } = open({ ...step, id: "st_on" });
    expect(screen.queryByRole("button", { name: "Spør videre" })).toBeNull();
    await user.type(screen.getByLabelText("Spør videre"), "hvorfor det?{Enter}");
    expect(send).toHaveBeenCalledWith("wrong", {}, "hvorfor det?");
    await user.click(button("Lagre svaret"));
    expect(send).toHaveBeenLastCalledWith("save", expect.anything(), null);
  });

  it("stand with what was asked next under them, and what could not be answered said there", () => {
    const next = { asked: "hvorfor det?", items: [], said: "Ingen av setningene holdt." };
    open({ ...step, id: "st_two", props: { turns: [first, next], kept: true, about: { title: "Omsetning per by", href: "/simple/a/by" } } });
    expect(screen.getByRole("heading", { level: 2, name: "hvorfor det?" })).toBeInTheDocument();
    expect(screen.getByText("Ingen av setningene holdt.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Omsetning per by" })).toHaveAttribute("href", "/simple/a/by");
    expect(screen.getByText(/Lagret blant svarene dine/)).toBeInTheDocument();
  });

  it("are sentences, with the numbers under each and nothing for what the reader may not see", async () => {
    const { user } = open(step);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByText("41,6")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Se tallene" })).toHaveLength(1);
    await user.click(button("Se tallene"));
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("can each be asked for as a chart", async () => {
    const calls = serve(() => ({ status: 503, body: {} }));
    const { user } = open(step);
    await user.click(button("Se tallene"));
    await user.click(button("Lag et diagram av dette"));
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(JSON.stringify(calls)).toContain("new_question");
  });
});

describe("the keyboard", () => {
  it("goes to the field that was refused", async () => {
    const step = makeStep("form", { fields: [{ name: "token", label: "Nøkkel" }] });
    const { again } = open(step, { sending: true });
    (document.activeElement as HTMLElement).blur();
    again({ sending: false, fieldErrors: { token: "Fyll ut dette feltet." } });
    expect(document.activeElement).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Fyll ut dette feltet.");
  });

  it("goes back to the button that asked what to change", async () => {
    const { user } = open(recorded("plan_review"));
    const name = recorded("plan_review").actions.find((a) => a.id === "change")!.label;
    await user.click(button(name));
    await user.click(button("Tilbake til planen"));
    expect(button(name)).toHaveFocus();
  });
});

describe("the registry", () => {
  it("has the server's components", () => {
    expect(Object.keys(STEPS).sort()).toEqual(
      ["choice", "column_review", "compose", "findings", "form", "message", "plan_review", "progress", "proposal", "report_setup", "result", "schedule", "table_preview"],
    );
  });
});

describe("every step", () => {
  it("focuses its title, and says where in the flow it stands", () => {
    open(recorded("goal"));
    expect(screen.getByRole("heading", { level: 1, name: "Hva vil du vite?" })).toHaveFocus();
    expect(screen.getByText("1 av 6")).toBeInTheDocument();
  });

  it("disables every action while an answer is on its way", () => {
    open(recorded("choose_source"), { sending: true });
    for (const b of screen.getAllByRole("button")) expect(b).toBeDisabled();
  });

  it("shows the server's error above the step", () => {
    open({ ...recorded("choose_source"), error: "Tilkoblingen virket ikke." });
    expect(screen.getByRole("alert")).toHaveTextContent("Tilkoblingen virket ikke.");
  });
});

describe("a draft", () => {
  it("is still there when the view is put up again on the same step, and gone on the next", async () => {
    const { user, unmount } = open({ ...recorded("goal"), id: "st_draft" });
    await user.type(screen.getByLabelText("Med egne ord"), "snitt per kunde");
    unmount();
    const again = open({ ...recorded("goal"), id: "st_draft" });
    expect(screen.getByLabelText("Med egne ord")).toHaveValue("snitt per kunde");
    again.unmount();
    open({ ...recorded("goal"), id: "st_other" });
    expect(screen.getByLabelText("Med egne ord")).toHaveValue("");
  });

  it("starts from what the server says was typed before", () => {
    const step = recorded("goal");
    open({ ...step, id: "st_typed", props: { ...step.props, text: "omsetning per by" } });
    expect(screen.getByLabelText("Med egne ord")).toHaveValue("omsetning per by");
  });
});

describe("choice", () => {
  it("answers with the pressed option", async () => {
    const { user, send } = open(recorded("choose_source"));
    await user.tab();
    await user.keyboard("{Enter}");
    expect(send).toHaveBeenCalledWith("continue", { selected: ["demo_accounting"] }, null);
  });

  it("sends the free text on Enter, and nothing while it is empty", async () => {
    const { user, send } = open(recorded("choose_source"));
    // Pressing a choice is the answer. The button that sends the text comes with the text.
    expect(screen.queryByRole("button", { name: "Fortsett" })).toBeNull();
    await user.type(screen.getByLabelText("Med egne ord"), "{Enter}");
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Velg et av valgene over, eller skriv ditt eget her.");
    await user.type(screen.getByLabelText("Med egne ord"), " Fiken {Enter}");
    expect(send).toHaveBeenCalledExactlyOnceWith("continue", { selected: [] }, "Fiken");
  });

  it("collects several options before it answers", async () => {
    const options = [
      { id: "a", label: "Kunder" },
      { id: "b", label: "Fakturaer" },
    ];
    const { user, send } = open(makeStep("choice", { options, multiple: true, selected: ["a"] }));
    await user.click(screen.getByRole("checkbox", { name: "Fakturaer" }));
    await user.click(screen.getByRole("checkbox", { name: "Kunder" }));
    await user.click(button("Fortsett"));
    expect(send).toHaveBeenCalledWith("continue", { selected: ["b"] }, null);
  });

  it("ticks all or none of many, and says what a table left out costs", async () => {
    const options = "abcdef".split("").map((id) => ({ id, label: `Tabell ${id}`, without: `Uten ${id} mangler noe.` }));
    const { user, send } = open(makeStep("choice", { options, multiple: true, selected: ["a"] }));
    expect(screen.getByText("1 av 6 valgt")).toBeInTheDocument();
    expect(screen.queryByText("Uten a mangler noe.")).toBeNull();
    expect(screen.getByText("Uten b mangler noe.")).toBeInTheDocument();
    await user.click(button("Velg alle"));
    expect(screen.queryByText(/mangler noe/)).toBeNull();
    await user.click(button("Fortsett"));
    expect(send).toHaveBeenCalledWith("continue", { selected: "abcdef".split("") }, null);
    await user.click(button("Velg ingen"));
    expect(screen.getByText("0 av 6 valgt")).toBeInTheDocument();
  });

  it("sends the choice that goes with the sheets", async () => {
    const options = [{ id: "Jan", label: "Jan" }, { id: "Feb", label: "Feb" }];
    const toggle = { name: "together", label: "Slå sammen", value: true };
    const { user, send } = open(makeStep("choice", { options, multiple: true, selected: ["Jan", "Feb"], toggle }));
    await user.click(button("Fortsett"));
    expect(send).toHaveBeenCalledWith("continue", { selected: ["Jan", "Feb"], together: true }, null);
    await user.click(screen.getByRole("checkbox", { name: "Slå sammen" }));
    await user.click(button("Fortsett"));
    expect(send).toHaveBeenLastCalledWith("continue", { selected: ["Jan", "Feb"], together: false }, null);
  });
});

describe("form", () => {
  const step = makeStep(
    "form",
    {
      fields: [
        { name: "company", label: "Firma", type: "text", required: true, value: "Demo AS" },
        { name: "token", label: "Nøkkel", type: "secret", required: true },
        { name: "days", label: "Dager", type: "number", required: false },
        { name: "env", label: "Miljø", type: "select", required: true, options: [{ id: "prod", label: "Produksjon" }] },
      ],
      guide: { title: "Slik finner du nøkkelen", steps: [{ text: "Åpne", link: { label: "innstillingene", url: "https://example.com/" } }] },
    },
    { actions: [{ id: "test", label: "Test tilkoblingen", kind: "primary" }, { id: "back", label: "Gå tilbake", kind: "quiet" }] },
  );

  it("returns every field, numbers in a form the server reads", async () => {
    const { user, send } = open(step);
    expect(screen.getByLabelText("Nøkkel")).toHaveAttribute("type", "password");
    expect(screen.getByRole("link", { name: "innstillingene" })).toHaveAttribute("href", "https://example.com/");
    await user.type(screen.getByLabelText("Nøkkel"), "s3cret");
    await user.type(screen.getByLabelText(/^Dager/), "1 000,5");
    await user.selectOptions(screen.getByLabelText("Miljø"), "prod");
    await user.click(button("Test tilkoblingen"));
    expect(send).toHaveBeenCalledWith(
      "test",
      { fields: { company: "Demo AS", token: "s3cret", days: "1000.5", env: "prod" } },
      null,
    );
    await user.click(button("Gå tilbake"));
    expect(send).toHaveBeenLastCalledWith("back", {}, null);
  });

  it("puts each message at its field, keeps what was typed and empties the secret", async () => {
    const { user, again } = open(step);
    await user.clear(screen.getByLabelText("Firma"));
    await user.type(screen.getByLabelText("Firma"), "Nordvik");
    await user.type(screen.getByLabelText("Nøkkel"), "s3cret");
    const fieldErrors = { env: "Velg et av alternativene." };
    again({ fieldErrors });
    expect(screen.getByLabelText("Miljø")).toHaveAccessibleDescription("Velg et av alternativene.");
    expect(screen.getByLabelText("Firma")).toHaveValue("Nordvik");
    expect(screen.getByLabelText("Nøkkel")).toHaveValue("");
    await user.type(screen.getByLabelText("Nøkkel"), "new");
    again({ fieldErrors });
    expect(screen.getByLabelText("Nøkkel")).toHaveValue("new");
  });
});

describe("progress", () => {
  const words = (tasks: object[]) => {
    const step = recorded("loading_mid");
    const { unmount } = open({ ...step, props: { ...step.props, tasks } });
    const said = screen.getAllByRole("listitem").map((r) => r.getAttribute("data-status"));
    unmount();
    return said;
  };

  it("always shows what is being worked on, also between two tasks", () => {
    const task = (status: string, more = {}) => ({ id: status + Math.random(), label: "x", status, ...more });
    expect(words([task("waiting"), task("waiting")])).toEqual(["running", "waiting"]);
    expect(words([task("done"), task("waiting"), task("waiting")])).toEqual(["done", "running", "waiting"]);
    expect(words([task("done"), task("running"), task("waiting")])).toEqual(["done", "running", "waiting"]);
    expect(words([task("done"), task("waiting", { detail: "Venter på en annen kjøring" })])).toEqual(["done", "waiting"]);
    expect(words([task("failed"), task("waiting")])).toEqual(["failed", "waiting"]);
    expect(words([task("done"), task("done")])).toEqual(["done", "done"]);
  });

  it("says each task's state in words and can be cancelled", async () => {
    const { user, cancel } = open(recorded("loading_mid"));
    const row = screen.getAllByRole("listitem");
    expect(row.map((r) => within(r).getByText(/Ferdig|Pågår|Venter/).textContent)).toEqual(["Ferdig", "Pågår", "Venter"]);
    expect(screen.getByRole("status")).toHaveTextContent("Henter radene");
    await user.click(button("Avbryt"));
    expect(cancel).toHaveBeenCalledOnce();
  });

  it("shows what was asked, and does not count while nobody knows whether it runs", async () => {
    const { step, session } = payload("loading_mid");
    const props = { step, session: { ...session, asked: "Ukens bestselger" }, sending: false, fieldErrors: {}, send: vi.fn(), cancel: vi.fn() };
    const ProgressStep = STEPS.progress;
    const { rerender } = show(<ProgressStep {...props} />);
    expect(screen.getByText("Ukens bestselger")).toBeInTheDocument();
    rerender(<ProgressStep {...props} offline />);
    expect(screen.getByText("Venter på nett")).toBeInTheDocument();
    expect(screen.queryByText(/Pågår/)).toBeNull();
    expect(button("Avbryt")).toBeEnabled();
  });
});

describe("how long it takes", () => {
  const wait = (usual_s: number | null) => {
    const step = recorded("loading_mid");
    return { ...step, props: { ...step.props, usual_s } };
  };

  it("says how long the same work took before, and that the page can be left", () => {
    open(wait(170));
    expect(screen.getByText("Tar som regel omtrent 3 minutter. Du kan gå fra siden, det fortsetter.")).toBeInTheDocument();
  });

  it("says nothing about work that is soon over", () => {
    open(wait(4));
    expect(screen.queryByText(/Tar som regel/)).toBeNull();
  });
});

describe("a long list of tables", () => {
  const step = () => {
    const own = ["Kunder", "Fakturaer"].map((label) => ({ id: `t_${label}`, label }));
    const more = [...["Avdelinger", "Bilag", "Bilagstyper", "Eiendeler", "Regnskapsår", "Kontoplan"].map((label) => ({ id: `t_${label}`, label, group: "Regnskap" })),
      { id: "t_Timer", label: "Timelister", group: "Timer" }];
    return makeStep("choice", { multiple: true, options: [...own, ...more], selected: own.map((o) => o.id) });
  };

  it("has the usual ones first and the rest folded under what they are about", async () => {
    const { user } = open(step());
    expect(screen.getByRole("checkbox", { name: "Kunder" })).toBeChecked();
    const fold = screen.getByText("Regnskap, 6").closest("details")!;
    expect(fold).not.toHaveAttribute("open");
    await user.click(screen.getByText("Regnskap, 6"));
    await user.click(within(fold).getByRole("button", { name: "Velg alle" }));
    expect(within(fold).getByText("6 valgt")).toBeInTheDocument();
    expect(screen.getByText("8 av 9 valgt")).toBeInTheDocument();
    await user.click(within(fold).getByRole("button", { name: "Velg ingen" }));
    expect(screen.getByText("2 av 9 valgt")).toBeInTheDocument();
  });

  it("finds one wherever it is folded, and says when there is none", async () => {
    const { user } = open(step());
    await user.type(screen.getByRole("searchbox", { name: "Finn en tabell" }), "timel");
    expect(screen.getByRole("checkbox", { name: "Timelister" })).toBeVisible();
    expect(screen.queryByRole("checkbox", { name: "Kunder" })).toBeNull();
    await user.type(screen.getByRole("searchbox", { name: "Finn en tabell" }), "xx");
    expect(screen.getByRole("status")).toHaveTextContent("Ingen tabeller passer til «timelxx».");
  });
});

describe("column_review", () => {
  it("counts the hidden ones and returns a decision for every column", async () => {
    const step = recorded("column_review");
    const { user, send } = open(step);
    expect(screen.getByText("6 av 29 kolonner er skjult")).toBeInTheDocument();
    await user.click(button("Skjul city i demo_customer"));
    expect(screen.getByText("7 av 29 kolonner er skjult")).toBeInTheDocument();
    expect(screen.getByText("I demo_customer. Skjult av deg.")).toBeInTheDocument();
    // The keyboard stays in the list being worked in.
    expect(button("Skjul is_inactive i demo_customer")).toHaveFocus();
    await user.click(button("Gjør synlig email i demo_customer"));
    await user.click(button("Ja, vis den"));
    await user.click(button("Lagre og fortsett"));
    const { decisions } = send.mock.calls[0][1];
    expect(decisions["landing.demo_customer"]).toMatchObject({ city: false, email: true, name: false, id: true });
    for (const t of step.props.tables)
      expect(Object.keys(decisions[`${t.schema}.${t.name}`])).toEqual(t.columns.map((c: any) => c.name));
  });

  it("asks before a column that looks private is shown, and a press too many opens nothing", async () => {
    const { user } = open(recorded("column_review"));
    await user.click(button("Gjør synlig email i demo_customer"));
    expect(screen.getByRole("group", { name: "Vis email for språkmodellen?" })).toBeInTheDocument();
    expect(screen.getByText("6 av 29 kolonner er skjult")).toBeInTheDocument();
    expect(button("Avbryt")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("group", { name: /språkmodellen/ })).toBeNull();
    expect(button("Gjør synlig email i demo_customer")).toHaveFocus();
    await user.keyboard("{Enter}");
    await user.click(button("Ja, vis den"));
    await user.keyboard("{Enter}");
    expect(screen.getByText("5 av 29 kolonner er skjult"), "the next one asks for itself").toBeInTheDocument();
  });

  it("says of each hidden column whether people see it, and lets the person choose", async () => {
    const step = recorded("column_review");
    const col = step.props.tables.flatMap((t: any) => t.columns).find((c: any) => c.name === "email");
    col.people = true;
    const { user, send } = open(step);
    expect(screen.getByText(/Folk ser den\./)).toBeInTheDocument();
    await user.click(button("Skjul den for alle: email"));
    expect(screen.queryByText(/Folk ser den\./)).toBeNull();
    await user.click(button("La folk se den: phone"));
    await user.click(button("Lagre og fortsett"));
    expect(send.mock.calls[0][1].people["landing.demo_customer"]).toEqual(["phone"]);
  });

  it("offers no choice for a column an engineer has masked", () => {
    const step = recorded("column_review");
    const col = step.props.tables.flatMap((t: any) => t.columns).find((c: any) => c.name === "email");
    Object.assign(col, { visible: false, fixed: true, reason: "maskert av en ingeniør" });
    open(step);
    expect(screen.queryByRole("button", { name: /^Gjør synlig email/ })).toBeNull();
    expect(screen.getByText(/maskert av en ingeniør/)).toBeInTheDocument();
  });

  it("leaves a column out of the load when asked to, and takes it back", async () => {
    const step = recorded("column_review");
    const table = step.props.tables.find((t: any) => t.name === "demo_customer");
    for (const c of table.columns) c.optional = c.name !== "id";
    const { user, send } = open(step);
    await user.click(button("Ikke hent den: email"));
    await user.click(button("Ikke hent den: phone"));
    expect(screen.getByText("4 av 27 kolonner er skjult")).toBeInTheDocument();
    await user.click(button("Hent phone i demo_customer"));
    await user.click(button("Lagre og fortsett"));
    expect(send.mock.calls[0][1].leave_out).toEqual(expect.objectContaining({ "landing.demo_customer": ["email"] }));
  });

  it("folds the columns that hold nothing, and leaves them all out in one press", async () => {
    const step = recorded("column_review");
    const table = step.props.tables.find((t: any) => t.name === "demo_customer");
    for (const c of table.columns) Object.assign(c, { optional: c.name !== "id", empty: ["city", "is_inactive"].includes(c.name) });
    const { user, send } = open(step);
    const fold = screen.getByText("2 kolonner uten innhold").closest("details")!;
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold).getByRole("button", { name: "Skjul city i demo_customer", hidden: true })).toBeInTheDocument();
    await user.click(screen.getByText("2 kolonner uten innhold"));
    await user.click(button("Ikke hent disse"));
    expect(screen.queryByText("2 kolonner uten innhold")).toBeNull();
    await user.click(button("Lagre og fortsett"));
    expect(send.mock.calls[0][1].leave_out["landing.demo_customer"]).toEqual(["city", "is_inactive"]);
  });

  it("has one line for each table when there are many columns", async () => {
    const step = recorded("column_review");
    const [first] = step.props.tables;
    first.columns.push(...Array.from({ length: 60 }, (_, i) => ({ name: `extra_${i}`, type: "VARCHAR", visible: i % 2 === 0 })));
    const { user, send } = open(step);
    const folds = screen.getAllByText(first.label, { selector: "summary" }).map((s) => s.closest("details")!);
    expect(folds).toHaveLength(2);
    folds.forEach((f) => expect(f).not.toHaveAttribute("open"));
    expect(folds[0].querySelector("summary")).toHaveTextContent(/kolonner$/);
    await user.click(folds[0].querySelector("summary")!);
    await user.click(within(folds[0]).getByRole("button", { name: /^Gjør synlig extra_1 / }));
    await user.click(button("Lagre og fortsett"));
    expect(send.mock.calls[0][1].decisions[`${first.schema}.${first.name}`].extra_1).toBe(true);
  });

  it("leads to the visible ones", async () => {
    const { user } = open(recorded("column_review"));
    await user.click(button("Se 23 synlige kolonner"));
    expect(screen.getByRole("heading", { name: "Synlig" })).toHaveFocus();
  });
});

describe("table_preview", () => {
  it("says in words which columns are hidden from the language model", () => {
    open(makeStep("table_preview", { columns: [{ name: "email", type: "VARCHAR", hidden: true }], rows: [["x"]], row_count: 1, truncated: false }));
    expect(screen.getByRole("columnheader")).toHaveTextContent("skjult for språkmodellen");
  });

  it("shows fifty rows at a time", async () => {
    const rows = Array.from({ length: 120 }, (_, i) => [i]);
    const { user } = open(makeStep("table_preview", { columns: [{ name: "n", type: "INTEGER" }], rows, row_count: 120, truncated: false }));
    expect(screen.getAllByRole("row")).toHaveLength(51);
    await user.click(button("Vis 50 til"));
    await user.click(button("Vis 20 til"));
    expect(screen.getAllByRole("row")).toHaveLength(121);
  });
});

describe("a spreadsheet", () => {
  const form = () =>
    makeStep("form", {
      fields: [
        { name: "file", label: "Fil", type: "file", required: true, value: "", accept: ".csv", max_bytes: 100 },
        { name: "name", label: "Navn", type: "text", required: true, value: "", from_file: "file" },
      ],
    });

  it("is sent when it is chosen, and names the table", async () => {
    const calls = serve(() => ({ body: { name: "Salgsbudsjett_2026.csv", size: 3 } }));
    const { user, send } = open(form());
    await user.upload(screen.getByLabelText(/^Fil/), new File(["a;b"], "salgsbudsjett_2026.csv"));
    expect(await screen.findByText("Salgsbudsjett_2026.csv")).toBeInTheDocument();
    expect(calls[0].at).toBe(`POST /wizard/sessions/${session.id}/upload?name=salgsbudsjett_2026.csv`);
    expect(screen.getByLabelText("Navn")).toHaveValue("Salgsbudsjett 2026");
    await user.click(button("Fortsett"));
    expect(send).toHaveBeenCalledWith("continue", { fields: { file: "Salgsbudsjett_2026.csv", name: "Salgsbudsjett 2026" } }, null);
  });

  it("can be several, each named after its file", async () => {
    const calls = serve((at) => ({ body: { name: new URLSearchParams(at.split("?")[1]).get("name"), size: 3 } }));
    const several = form();
    several.id = "several";
    several.props.fields[0].multiple = true;
    const { user, send } = open(several);
    expect(screen.getByText("Velg filer")).toBeInTheDocument();
    await user.upload(screen.getByLabelText(/^Fil/), [new File(["a"], "timer.csv"), new File(["b"], "kunder.csv")]);
    expect(await screen.findByText("timer.csv, kunder.csv")).toBeInTheDocument();
    expect(calls.map((c) => c.at.split("?")[1])).toEqual(["name=timer.csv", "name=kunder.csv&more=true"]);
    expect(screen.queryByLabelText("Navn")).toBeNull();
    await user.click(button("Fortsett"));
    expect(send).toHaveBeenCalledWith("continue", { fields: { file: "timer.csv", name: "Timer" } }, null);
  });

  it("that is too big, empty or gets lost is said beside the field", async () => {
    const calls = serve(() => ({ status: 409, body: {} }));
    const { user } = open(form());
    await user.upload(screen.getByLabelText(/^Fil/), new File(["x".repeat(101)], "a.csv"));
    expect(screen.getByRole("alert")).toHaveTextContent("for stor");
    await user.upload(screen.getByLabelText(/^Fil/), new File([], "tom.csv"));
    expect(screen.getByRole("alert")).toHaveTextContent("tom.csv er tom. Velg en annen fil.");
    expect(calls).toHaveLength(0);
    await user.upload(screen.getByLabelText(/^Fil/), new File(["x"], "a.csv"));
    expect(await screen.findByText("Filen kom ikke fram. Velg den på nytt.")).toBeInTheDocument();
  });

  it("follows the file with its name until somebody has typed one", async () => {
    let name = "Vaktliste.xlsx";
    serve(() => ({ body: { name, size: 3 } }));
    const { user } = open(form());
    const pick = async (file: string) => {
      name = file;
      await user.upload(screen.getByLabelText(/^Fil/), new File(["a"], "a.csv"));
      await screen.findByText(file);
    };
    await pick("Vaktliste.xlsx");
    await pick("Vaktliste fra Arne.xlsx");
    expect(screen.getByLabelText("Navn")).toHaveValue("Vaktliste fra Arne");
    await user.clear(screen.getByLabelText("Navn"));
    await user.type(screen.getByLabelText("Navn"), "Vakter");
    await pick("Vaktliste.xlsx");
    expect(screen.getByLabelText("Navn")).toHaveValue("Vakter");
  });

  it("is as it was left after one step back and forward again", async () => {
    const back = { actions: [{ id: "back", label: "Gå tilbake", kind: "quiet" }, { id: "continue", label: "Fortsett", kind: "primary" }] } as const;
    const step = () => ({ ...form(), ...back, state: "upload", title: "Last opp" }) as unknown as Step;
    const first = open({ ...step(), id: "a first" });
    await first.user.type(screen.getByLabelText("Navn"), "Vakter");
    await first.user.click(button("Gå tilbake"));
    first.unmount();
    const again = open({ ...step(), id: "another" });
    expect(screen.getByLabelText("Navn")).toHaveValue("Vakter");
    await again.user.click(button("Fortsett"));
    again.unmount();
    open({ ...step(), id: "a third" });
    expect(screen.getByLabelText("Navn"), "an answer that was sent is the server's").toHaveValue("");
  });

  const preview = () =>
    makeStep(
      "table_preview",
      {
        columns: [{ name: "Kode", type: "VARCHAR" }, { name: "Beløp", type: "DECIMAL(18,2)" }],
        rows: [["A1", 196000.5]],
        row_count: 40,
        truncated: false,
        choices: [
          { key: "Kode", label: "Kode", kind: "text", misfits: { number: 3, date: 40 } },
          { key: "Beløp", label: "Beløp", kind: "number", misfits: { number: 0, date: 40 } },
        ],
        kinds: [{ id: "text", label: "Tekst" }, { id: "number", label: "Tall" }, { id: "date", label: "Dato" }, { id: "skip", label: "Ta ikke med" }],
        header: { value: "3", options: [{ id: "1", label: "Rad 1: Budsjett" }, { id: "3", label: "Rad 3: Kode, Beløp" }, { id: "0", label: "Ingen" }] },
        notes: [{ tone: "info", text: "Den siste raden er en sum." }],
      },
      { actions: [{ id: "reread", label: "Les på nytt", kind: "secondary" }, { id: "load", label: "Hent inn", kind: "primary" }] },
    );

  it("asks what each column is, and says what would be lost", async () => {
    const { user, send } = open(preview());
    expect(screen.getByText("Den siste raden er en sum.")).toBeInTheDocument();
    expect(screen.queryByText(/ikke er tall/)).toBeNull();
    await user.selectOptions(screen.getByLabelText("Innhold i Kode"), "number");
    expect(screen.getByText("3 av 40 rader har noe som ikke er tall her. De cellene blir tomme.")).toBeInTheDocument();
    await user.click(button("Hent inn"));
    expect(send).toHaveBeenCalledWith("load", { kinds: { Kode: "number", Beløp: "number" } }, null);
  });

  it("covers private columns until they are asked for, and says what it read", async () => {
    const step = preview();
    step.props.columns[0].private = true;
    Object.assign(step.props.choices[0], { kind: "skip", birth: true, unread: { number: [{ row: 4, text: null }, { row: 9, text: null }] } });
    Object.assign(step.props.choices[1], { filled: 38, ways: { number: 2 }, hours: ["7:30", 7.5], without: [{ row: 17 }, { row: 43 }],
      unread: { date: [{ row: 4, text: "7:30" }] } });
    const { user } = open(step);
    expect(screen.queryByText("A1")).toBeNull();
    expect(screen.getByText("Dekket til på skjermen: Kode.")).toBeInTheDocument();
    expect(screen.getByText(/^Ser ut som fødselsnumre, og blir ikke med/)).toBeInTheDocument();
    expect(screen.getByText("Skrevet på 2 måter, alle 38 forstått. 7:30 leses som 7,5. Mangler i 2 rader. Rad 17, 43.")).toBeInTheDocument();
    await user.click(button("Vis"));
    expect(screen.getByText("A1")).toBeInTheDocument();
    await user.click(button("Dekk til"));
    expect(screen.queryByText("A1")).toBeNull();
    await user.selectOptions(screen.getByLabelText("Innhold i Kode"), "number");
    expect(screen.getByText(/De cellene blir tomme\. Rad 4, 9 …/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Innhold i Beløp"), "date");
    expect(screen.getByText(/De cellene blir tomme\. Rad 4: 7:30 …/)).toBeInTheDocument();
  });

  it("is read again when another row has the headers", async () => {
    const { user, send } = open(preview());
    expect(screen.queryByRole("button", { name: "Les på nytt" })).toBeNull();
    await user.selectOptions(screen.getByLabelText("Overskriftene står i"), "1");
    expect(send).toHaveBeenCalledWith("reread", { header: "1" }, null);
  });
});

describe("plan_review", () => {
  it("builds on the primary action", async () => {
    const { user, send } = open(recorded("plan_review"));
    expect(screen.getByText("Måned, Kunde, Omsetning")).toBeInTheDocument();
    await user.click(button("Regn ut"));
    expect(send).toHaveBeenCalledWith("build", {}, null);
  });

  it("keeps the steps folded, and says who wrote them", async () => {
    const ready = recorded("plan_review");
    const { user } = open(ready);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(ready.body!);
    expect(screen.queryByText(ready.props.steps[0])).toBeNull();
    await user.click(button("Slik regnes det ut"));
    expect(screen.getByText(ready.props.steps[0])).toBeInTheDocument();
    cleanup();
    const built = recorded("plan_review");
    built.props.origin = "built";
    open(built);
    expect(screen.queryByText(built.props.steps[0])).toBeNull();
    expect(screen.getByText(/^Regnestykket er satt opp av kunstig intelligens/)).toBeInTheDocument();
  });

  it("uses the plan's own names for the columns", () => {
    const step = recorded("plan_review");
    step.props.labels = { customer_revenue: "Solgt for" };
    open(step);
    expect(screen.getByText("Måned, Kunde, Solgt for")).toBeInTheDocument();
  });

  it("asks what to change before it sends a change", async () => {
    const { user, send } = open(recorded("plan_review"));
    await user.click(button("Endre noe"));
    expect(send).not.toHaveBeenCalled();
    const field = screen.getByLabelText("Endre noe");
    expect(field).toHaveFocus();
    // What is being corrected is still there to read.
    expect(screen.getByText("Måned, Kunde, Omsetning")).toBeInTheDocument();
    await user.type(field, "Bare 2026{Enter}");
    expect(send).toHaveBeenCalledExactlyOnceWith("change", {}, "Bare 2026");
    await user.click(button("Tilbake til planen"));
    expect(button("Regn ut")).toBeInTheDocument();
  });
});

describe("result", () => {
  it("shows how a number of the whole group is worked out, with its line of SQL, and no rows that have nothing to do with it", async () => {
    const steps = ["Teller bokstavene i navnet på hver by."];
    serve(() => ({ body: { ...fixtures.drill, rows: [], row_count: 0, truncated: false, saved: false, parts: [], chain: [], steps, sql: "LENGTH(city)" } }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(button(/^293.334, vis radene bak$/));
    const panel = await screen.findByRole("dialog", { name: "Slik ble tallet til" });
    expect(await within(panel).findByText(steps[0])).toBeInTheDocument();
    expect(within(panel).getByText("LENGTH(city)")).toBeInTheDocument();
    expect(within(panel).queryByRole("table")).toBeNull();
    expect(within(panel).queryByRole("button", { name: /Excel/ })).toBeNull();
    expect(within(panel).queryByText(/Radene under/)).toBeNull();
  });

  it("opens the whole voucher from a number in the rows, and stands where it was when that is closed", async () => {
    const columns = [["posting_date", "DATE"], ["account_number", "INTEGER"], ["account_name", "VARCHAR"], ["customer_name", "VARCHAR"], ["amount", "DECIMAL(18,2)"]];
    const postings = {
      columns: columns.map(([name, type]) => ({ name, type, ...(name === "amount" ? { adds: true } : {}) })),
      rows: [["2025-01-03", 5000, "Lønn", null, 40000], ["2025-01-03", 1920, "Bankinnskudd", null, -40000]],
      row_count: 2,
      truncated: false,
    };
    const calls = serve((at) => ({
      body: at.includes("/vouchers")
        ? { more: false, source: "Tripletex", vouchers: [{ number: "7-2025", day: "2025-01-03", address: "https://tripletex.no/execute/voucher?act=view&id=9", table: postings }] }
        : { ...fixtures.drill, leads: ["invoice_number"], how: ["Summerer beløp uten mva."], loaded: [{ id: "all_loaded_0", label: "Alt er hentet", status: "pass", detail: "Stemmer med saldobalansen." }] },
    }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(button(/^293.334, vis radene bak$/));
    const rows = await screen.findByRole("dialog", { name: "Slik ble tallet til" });
    const how = await within(rows).findByRole("button", { name: "Slik er det regnet ut" });
    expect(within(rows).getByText("Stemmer med saldobalansen."), "only what is wrong stands in the open").not.toBeVisible();
    await user.click(how);
    expect(within(rows).getByText("Stemmer med saldobalansen.")).toBeVisible();
    expect(within(rows).getByText("Summerer beløp uten mva.")).toBeVisible();
    expect(within(rows).queryByRole("button", { name: "Kopier lenke" }), "what is not saved has no address").toBeNull();
    const [first] = within(rows).getAllByRole("button", { name: /vis bilaget$/ });
    await user.click(first);
    const voucher = await screen.findByRole("dialog", { name: /^Bilagene til faktura/ });
    const link = await within(voucher).findByRole("link", { name: "Åpne bilaget i Tripletex" });
    expect(link).toHaveAttribute("href", "https://tripletex.no/execute/voucher?act=view&id=9");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(voucher).getByText("Bilag 7-2025, 3. jan. 2025")).toBeInTheDocument();
    expect(within(voucher).queryByRole("columnheader", { name: "Kunde" }), "a column that is empty on every line").toBeNull();
    expect(within(voucher).getAllByRole("row")).toHaveLength(4);
    expect(calls.some((c) => /vouchers\?by=invoice_number&value=\d+/.test(c.at))).toBe(true);
    act(() => window.history.back());
    await waitFor(() => expect(screen.getAllByRole("dialog")).toHaveLength(1));
    expect(screen.getByRole("dialog", { name: "Slik ble tallet til" })).toBeInTheDocument();
  });

  it("opens the rows behind a number and compares their sum with it", async () => {
    const calls = serve(() => ({ body: fixtures.drill }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    const number = button(/^293.334, vis radene bak$/);
    await user.click(number);
    const panel = await screen.findByRole("dialog", { name: "Slik ble tallet til" });
    await within(panel).findByText(/^Tallet stemmer med radene under/);
    expect(within(panel).getAllByText(/^november 2026, Aasen Landskap AS: 293.334$/)[0]).toBeInTheDocument();
    expect(decodeURIComponent(calls[0].at).replace(/\+/g, " ")).toBe(
      `GET /wizard/sessions/${session.id}/drill?customer_name=Aasen Landskap AS&period=2026-11-01 00:00:00&locale=nb`,
    );
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(number).toHaveFocus();
  });

  it("says how many rows there are in all, shows the month first and fetches the rest", async () => {
    const row = (i: number) => [String(i), "2026-11-03", "Aasen Landskap AS", false, 1];
    const drill = { ...fixtures.drill, row_count: 520, truncated: true, opening: { rows: 2, text: "Før november 2026 var saldoen 1,00." } };
    const calls = serve((at) => ({
      body: at.includes("skip=500")
        ? { ...drill, opening: null, chain: [], truncated: false, rows: Array.from({ length: 20 }, (_, i) => row(500 + i)) }
        : { ...drill, rows: Array.from({ length: 500 }, (_, i) => row(i)) },
    }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(button(/^293.334, vis radene bak$/));
    const panel = await screen.findByRole("dialog", { name: "Slik ble tallet til" });
    expect(await within(panel).findByText("Før november 2026 var saldoen 1,00.")).toBeInTheDocument();
    expect(within(panel).getAllByRole("row")).toHaveLength(3);
    expect(within(panel).getByText("Viser 2 av 520 rader.")).toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "Vis alle 520" }));
    for (;;) {
      const more = within(panel).queryByRole("button", { name: /^Vis \d+ til$/ });
      if (!more) break;
      await user.click(more);
    }
    await waitFor(() => expect(within(panel).getAllByRole("row")).toHaveLength(521));
    expect(calls.filter((c) => c.at.includes("skip="))).toHaveLength(1);
  });

  it("closes the rows behind a number on the browser's Back, and stays on the page", async () => {
    serve(() => ({ body: fixtures.drill }));
    const { user } = open(recorded("result"));
    const before = window.location.pathname;
    await user.click(button("Vis tallene"));
    await user.click(button(/^293.334, vis radene bak$/));
    await screen.findByRole("dialog", { name: "Slik ble tallet til" });
    expect(window.history.state).toEqual({ sheet: 1 });
    act(() => {
      window.history.replaceState(null, "");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(window.location.pathname).toBe(before);
  });

  it("uses the answer's own column names and unit", async () => {
    const step = recorded("result");
    step.props.table.columns[2].label = "Solgt for";
    step.props.headline.unit = "kr";
    const { user } = open(step);
    await user.click(button("Vis tallene"));
    expect(screen.getByRole("columnheader", { name: "Solgt for" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /^solgt for, .+ Høyest er .+\skr \(/ })).toBeInTheDocument();
  });

  it("says at the number how it differs from the question, and on request what it takes for granted", async () => {
    const step = recorded("result");
    step.props.answer.caveat = "Dette er driftsmarginen.";
    step.props.answer.assumptions = ["Kreditnotaer er trukket fra."];
    const { user } = open(step);
    const caveat = screen.getByText("Dette er driftsmarginen.");
    const checks = button(/kontroller? stemmer/i);
    expect(caveat.compareDocumentPosition(checks) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText("Kreditnotaer er trukket fra.")).toBeNull();
    await user.click(button("Slik er det regnet ut"));
    expect(screen.getByRole("heading", { name: "Forutsetninger" })).toBeInTheDocument();
    expect(screen.getByText("Kreditnotaer er trukket fra.")).toBeInTheDocument();
  });

  it("lists what moved the number, with the whole change last", () => {
    const step = recorded("result");
    Object.assign(step.props.headline, {
      unit: "%",
      comparison: {
        name: "marginen", period: "2026-10-01", previous_period: "2026-09-01", value: 84.54, previous: 79.61, change: 4.93,
        assumed: "down", holds: false, missing: false,
        parts: [
          { label: "Salgsinntekt", from: 1000000, to: 1300000, effect: 5.1 },
          { label: "Lønn", from: 150000, to: 152000, effect: -0.17 },
        ],
      },
    });
    open(step);
    const table = screen.getByRole("region", { name: "Hva som endret tallet" });
    const rows = within(table).getAllByRole("row").map((r) => r.textContent!.replace(/[\u00a0\u202f]/g, " "));
    expect(rows[0]).toBe("Del av tallet" + "september 2026" + "oktober 2026" + "Virkning, prosentpoeng");
    expect(rows[1]).toBe("Salgsinntekt" + "1 000 000" + "1 300 000" + "+5,1");
    expect(rows[2]).toContain("−0,2");
    expect(rows[3]).toBe("Endring i alt" + "+4,9");
  });

  it("lists which group moved the number, and names it at the figure", () => {
    const step = recorded("result");
    Object.assign(step.props.headline, {
      unit: "%",
      comparison: {
        name: "marginen", period: "2026-10-01", previous_period: "2026-09-01", value: 32.76, previous: 41.67, change: -8.91,
        assumed: "down", holds: true, missing: false, by: "Varegruppe", relative_to: "Salg før rabatt",
        parts: [
          { label: "Rabatt", from: 23646.42, to: 175358.18, effect: -6.79 },
          { label: "Varekostnad", from: 450468, to: 783027, effect: -2.12 },
          { label: "Salg før rabatt", from: 795951, to: 1339849, effect: 0 },
        ],
        groups: [
          { label: "Elektroverktøy", from: 30.89, to: 3.93, effect: -8.65, part: "Rabatt" },
          { label: null, from: null, to: 12, effect: 0.04, part: null },
        ],
        rest: { count: 3, effect: -0.3 },
      },
    });
    open(step);
    expect(screen.getByText(/Størst utslag ga Elektroverktøy, der tallet gikk fra 30,9.% til 3,9.%\. Det som trakk mest der, var: Rabatt\./))
      .toBeInTheDocument();
    const table = screen.getByRole("region", { name: "Endringen per varegruppe" });
    const rows = within(table).getAllByRole("row").map((r) => r.textContent!.replace(/[\u00a0\u202f]/g, " "));
    expect(rows[1]).toBe("Elektroverktøy" + "30,9 %" + "3,9 %" + "−8,7");
    expect(rows[2]).toMatch(/12,0 %0,0$/);
    expect(rows[3]).toBe("3 til" + "−0,3");
    expect(rows[4]).toBe("Endring i alt" + "−8,9");
    expect(screen.getByText(/Delene er målt mot «Salg før rabatt»/)).toBeInTheDocument();
  });

  it("says when the rows give another sum", async () => {
    serve(() => ({ body: { ...fixtures.drill, aggregate_value: 1 } }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(button(/^293.334/));
    expect(await screen.findByText(/men regnet ut fra radene under blir det/)).toBeInTheDocument();
  });

  it("says what else is known of the customer that was pressed, and who has a name like it", async () => {
    const days = { name: "usual_days_late", type: "DOUBLE", label: "Vanligvis for sent", unit: "dager" };
    const about = {
      name: "Bergli Bygg AS",
      like: [{ name: "BERGLI BYGG", value: 41000 }],
      column: { name: "v", type: "DECIMAL(18,2)", label: "Skyldig", unit: "kr" },
      numbers: [{ slug: "how-customers-pay", title: "Hvordan kundene betaler", as_of: "2026-12-30", columns: [days], row: [26] }],
    };
    serve(() => ({ body: { ...fixtures.drill, about } }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(screen.getAllByRole("button", { name: /vis radene bak/ })[0]);
    const panel = (await screen.findByRole("heading", { name: "Mer om Bergli Bygg AS" })).closest("section")!;
    expect(panel).toHaveTextContent(/BERGLI BYGG ligner, og står for seg selv med 41.000/);
    expect(within(panel).getByText("Vanligvis for sent").closest("div")).toHaveTextContent("26 dager");
    expect(within(panel).getByRole("link", { name: /Hvordan kundene betaler, per 30/ })).toHaveAttribute("href", "/simple/answers/how-customers-pay");
  });

  it("says once what is the same on every row behind a number", async () => {
    const step = recorded("result");
    const { columns, rows } = fixtures.drill as any;
    const more = { columns: [...columns, { name: "account_number", type: "INTEGER", label: "Konto" }], rows: [0, 1, 2].map((i) => [...rows[i % rows.length], 1920]) };
    serve(() => ({ body: { ...fixtures.drill, ...more, row_count: 3 } }));
    const { user } = open(step);
    await user.click(button("Vis tallene"));
    await user.click(screen.getAllByRole("button", { name: /vis radene bak/ })[0]);
    expect(await screen.findByText(/På alle radene her: .*Konto: 1920/)).toBeInTheDocument();
    expect(within(screen.getByRole("dialog")).queryByRole("columnheader", { name: /Konto/ })).toBeNull();
  });

  it("opens the rows behind every number that has some, and no other looks pressed", async () => {
    const step = recorded("result");
    const { table } = step.props;
    table.columns.push({ name: "budget", type: "DECIMAL(18,2)", label: "Budsjett" }, { name: "share", type: "DOUBLE", label: "Andel" });
    table.rows.forEach((r: any[], i: number) => r.push(1000 + i, 5));
    step.props.opens = [step.props.headline.metric, "budget"];
    const calls = serve(() => ({ body: { ...fixtures.drill, aggregate_value: 1000 } }));
    const { user } = open(step);
    await user.click(button("Vis tallene"));
    expect(screen.getAllByRole("button", { name: /vis radene bak/ })).toHaveLength(2 * table.rows.length);
    await user.click(button(/^1.000.*vis radene bak/));
    expect(await screen.findByText(/^Tallet stemmer med radene under/)).toBeInTheDocument();
    expect(calls[calls.length - 1].at).toContain("of=budget");
    expect(screen.getByRole("dialog")).toHaveTextContent("Budsjett");
  });

  it("opens with the parts in order, without cents until they are asked for", async () => {
    const parts = [{ name: "sales", label: "Salg", value: 900000 }, { name: "cost", label: "Innkjøp", value: -606666.26 }];
    serve(() => ({ body: { ...fixtures.drill, parts } }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    // The name does what the number beside it does.
    await user.click(screen.getAllByRole("cell", { name: "Aasen Landskap AS" })[0]);
    const panel = await screen.findByRole("dialog");
    await within(panel).findByRole("table");
    const made = panel.querySelector(".sv-made-of")!;
    expect(made.compareDocumentPosition(within(panel).getByRole("table")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(made.textContent!.replace(/\s/g, " ")).toBe("Salg900 000Innkjøp−606 666Igjen293 334");
    expect(within(panel).getByRole("table").textContent).not.toMatch(/\d,\d\d/);
    await user.click(within(panel).getByRole("button", { name: "Søk, summer og øre" }));
    await user.click(within(panel).getByRole("checkbox", { name: "Vis øre" }));
    expect(within(panel).getByRole("table").textContent).toMatch(/\d,\d\d/);
  });

  it("has the amount that was pressed beside the first column on a phone", async () => {
    const { columns, rows } = fixtures.drill as any;
    const at = columns.findIndex((c: any) => c.name === "amount_ex_vat");
    serve(() => ({ body: { ...fixtures.drill, columns: columns.map((c: any, i: number) => ({ ...c, ...(i === at && { adds: true, label: "Beløp" }) })) } }));
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {} }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(screen.getAllByRole("cell", { name: "Aasen Landskap AS" })[0]);
    const panel = await screen.findByRole("dialog");
    // As the bank shows it: who, when and how much. All of the columns are one press further.
    const list = (await within(panel).findByText("Alle kolonnene, søk og summer")).closest(".sv-sheet")!.querySelector(".sv-statement")!;
    expect(list.querySelector("li")!.textContent!.replace(/\s/g, " ")).toMatch(/\d{4}.*\d$/);
    expect(within(panel).queryByRole("table")).toBeNull();
    await user.click(within(panel).getByRole("button", { name: "Alle kolonnene, søk og summer" }));
    const table = within(panel).getByRole("table");
    expect(at).toBeGreaterThan(1);
    const heads = within(table).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads[1]).toContain("Beløp");
    expect(within(table).getAllByRole("row")).toHaveLength(rows.length + 1);
  });

  it("has the column an average is of beside the first column on a phone", async () => {
    serve(() => ({ body: { ...fixtures.drill, made: { how: "avg", column: "amount_ex_vat", per: null } } }));
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {} }));
    const { user } = open(recorded("result"));
    await user.click(button("Vis tallene"));
    await user.click(screen.getAllByRole("cell", { name: "Aasen Landskap AS" })[0]);
    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText(/^Tallet er gjennomsnittet av .+ i radene under/)).toBeInTheDocument();
    const fold = within(panel).queryByRole("button", { name: "Alle kolonnene, søk og summer" });
    if (fold) await user.click(fold);
    expect(within(panel).getAllByRole("columnheader")[1]).toHaveTextContent(/amount|beløp/i);
  });

  it("does not open rows by a value the reader cannot see", async () => {
    const step = recorded("result");
    step.props.table.columns[1].hidden = true;
    const { user } = open(step);
    await user.click(button("Vis tallene"));
    expect(screen.queryByRole("button", { name: /vis radene bak/ })).toBeNull();
    expect(screen.getByRole("columnheader", { name: /Kunde/ })).toHaveTextContent("skjult");
  });

  it("confirms, or asks what is wrong", async () => {
    const { user, send } = open(recorded("result"));
    await user.click(button("Dette stemmer"));
    expect(send).toHaveBeenLastCalledWith("confirm", {}, null);
    await user.click(button("Endre noe"));
    await user.type(screen.getByLabelText("Endre noe"), "Mangler kreditnotaer{Enter}");
    expect(send).toHaveBeenLastCalledWith("wrong", {}, "Mangler kreditnotaer");
  });
});

describe("a changed answer", () => {
  it("is saved with the same green button as any other, and what goes in the place of the old one is asked for by itself", async () => {
    const step = recorded("result");
    step.actions = [
      { id: "confirm", label: "Lagre svaret", kind: "primary" },
      { id: "wrong", label: "Endre noe", kind: "secondary" },
      { id: "swap", label: "Bytt ut det gamle", kind: "quiet" },
      { id: "previous", label: "Vis det forrige", kind: "quiet" },
    ];
    const { user, send } = open(step);
    for (const [name, id] of [["Bytt ut det gamle", "swap"], ["Lagre svaret", "confirm"], ["Vis det forrige", "previous"]]) {
      await user.click(button(name));
      expect(send.mock.lastCall![0]).toBe(id);
    }
  });

  it("asks with the question itself over the field when there is nothing to pick from", () => {
    const step = recorded("goal");
    step.title = "Hva vil du endre?";
    step.props.options = [];
    open(step);
    expect(screen.getByLabelText("Hva vil du endre?")).toBeInTheDocument();
  });
});

describe("schedule", () => {
  it("returns the chosen one, starting from the server's", async () => {
    const { user, send } = open(recorded("schedule"));
    const daily = screen.getByRole("radio", { name: "Hver morgen kl. 06" });
    expect(daily).toBeChecked();
    daily.focus();
    await user.keyboard("{ArrowDown}");
    await user.click(button("Lagre"));
    expect(send).toHaveBeenCalledWith("save", { selected: "weekly" }, null);
    expect(screen.getByText(/Europe\/Oslo/)).toBeInTheDocument();
  });
});

describe("message", () => {
  it("shows text and details, links as links and the rest as answers", async () => {
    const step = recorded("source_done");
    step.props.details = "HTTP 500";
    const { user, send } = open(step);
    expect(screen.getByText("HTTP 500")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Til forsiden" })).toHaveAttribute("href", "/simple");
    await user.click(button("Koble til en kilde til"));
    expect(send).toHaveBeenLastCalledWith("another", {}, null);
    await user.click(button("Still det første spørsmålet"));
    expect(send).toHaveBeenLastCalledWith("ask", {}, null);
  });

  it("makes the engineer view the one / opens when it is followed", async () => {
    const step = makeStep("message", { tone: "problem", text: "x" }, {
      actions: [{ id: "engineer", label: "Åpne ingeniørvisningen", kind: "quiet", href: "/" }],
    });
    const { user } = open(step);
    const link = screen.getByRole("link");
    document.body.addEventListener("click", (e) => e.preventDefault(), { once: true });
    await user.click(link);
    expect(sessionStorage.getItem("havn_view")).toBe("engineer");
    sessionStorage.clear();
  });
});

describe("compose", () => {
  it("lays out its children and returns the fields", async () => {
    const { user, send } = open(
      makeStep("compose", {
        children: [
          { kind: "text", value: "Hvilken konto?" },
          { kind: "note", tone: "info", value: "Se i hovedboken." },
          { kind: "heading", value: "Slik regnes de nye ut" },
          { kind: "text", title: "Omsetning", value: "Summerer ordrene." },
          { kind: "table", columns: ["account"], rows: [["3000"]] },
          { kind: "field", name: "account", label: "Konto", type: "text", required: true },
        ],
      }),
    );
    expect(screen.getByText("Hvilken konto?")).toBeInTheDocument();
    expect(screen.getByText("Se i hovedboken.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Slik regnes de nye ut" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Omsetning" }).nextSibling).toHaveTextContent("Summerer ordrene.");
    expect(screen.getByRole("cell", { name: "3000" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Konto"), "3100{Enter}");
    expect(send).toHaveBeenCalledWith("continue", { fields: { account: "3100" } }, null);
  });
});
