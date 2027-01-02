import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import ChecksList from "../parts/ChecksList";
import ChecksSummary, { together } from "../parts/ChecksSummary";
import { checksSummary } from "../summary";
import userEvent from "@testing-library/user-event";
import Method, { Assumed } from "../parts/Method";
import { EngineerContext } from "../context";
import { show } from "./helpers";

// As one person has it: what is for several is tried where it is.
vi.mock("../brought", () => ({ brought: () => ({}) }));

afterEach(cleanup);

const openTables = () => userEvent.click(screen.getByRole("button", { name: /Excel, Power BI|^Tabellene den leser fra$/ }));

const outside = { table: "gold.overdue_by_customer", file: "transform/gold/overdue by customer.sql" };

describe("where an answer is found outside the simple view", () => {
  it("names the table, for everyone", async () => {
    show(<Method of={{ outside: { ...outside, file: null } }} />, "en");
    expect(screen.queryByText(/gold\./)).toBeNull();
    await openTables();
    expect(screen.getByText("The numbers are in the table gold.overdue_by_customer.")).toBeInTheDocument();
    expect(screen.queryByText("Open the model in the engineer view")).toBeNull();
  });

  it("links the model for someone who may open the engineer view", async () => {
    show(
      <EngineerContext.Provider value={true}>
        <Method of={{ outside }} />
      </EngineerContext.Provider>,
      "en",
    );
    await openTables();
    expect(screen.getByRole("link", { name: "Open the model in the engineer view" })).toHaveAttribute(
      "href",
      "/build?file=transform%2Fgold%2Foverdue%20by%20customer.sql",
    );
  });

  it("keeps the model link from someone who may not, even when the file is known", async () => {
    show(<Method of={{ outside }} />, "en");
    await openTables();
    expect(screen.queryByText("Open the model in the engineer view")).toBeNull();
  });

  it("says nothing when the answer has no table", () => {
    show(<Method of={{ summary: "Sum of invoices." }} />, "en");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("what an answer reads", () => {
  const of = { sources: ["bronze.acc_ledger_posting", "landing.tripletex_a", "landing.tripletex_b"], read_from: ["Posteringene i regnskapet fra Tripletex", "Tripletex", "Tripletex"] };

  it("is said in words, once each, and the names of the tables are for those with the engineer view", async () => {
    const { rerender } = show(<Method of={of} />);
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Posteringene i regnskapet fra Tripletex", "Tripletex"]);
    expect(screen.queryByText(/landing\./)).toBeNull();
    rerender(
      <EngineerContext.Provider value={true}>
        <Method of={of} />
      </EngineerContext.Provider>,
    );
    await openTables();
    expect(screen.getByText("bronze.acc_ledger_posting, landing.tripletex_a, landing.tripletex_b")).toBeInTheDocument();
  });
});

describe("the notes of the checks", () => {
  const note = (name: string, detail = "ikke kontrollert mot kilden") => ({ id: `metric_${name}`, label: name, status: "warn" as const, detail });
  it("says the same thing once, and of what", () => {
    const other = { id: "control_x", label: "Salg", status: "warn" as const, detail: "avviker" };
    expect(together([note("Frakt"), other, note("Lønn")]).map((c) => c.detail)).toEqual(["ikke kontrollert mot kilden: Frakt, Lønn", "avviker"]);
    expect(together([note("Frakt"), note("Lønn", "0 på alle rader")]).map((c) => c.detail)).toEqual(["ikke kontrollert mot kilden: Frakt", "0 på alle rader: Lønn"]);
  });
  it("say that something did not agree first, and what was done", async () => {
    const line = "Kostnader i regnskapet: 10 mot 12. Beregningen ble skrevet om.";
    show(<ChecksSummary checks={[{ id: "a", label: "Kostnader", status: "pass" }, { id: "b", label: "Salg", status: "pass" }]} mended={[line]} />);
    await userEvent.setup().click(screen.getByRole("button", { name: /«Kostnader i regnskapet» stemte ikke først, og ble rettet/ }));
    expect(screen.getByText(line)).toBeInTheDocument();
  });
});

describe("the list of checks", () => {
  it("says once that the calculation was changed, and keeps what differs because of it in the list", () => {
    show(
      <ChecksSummary
        checks={[
          { id: "calculation_changed", label: "Beregningen er endret", status: "warn" },
          { id: "a", label: "Varekostnad", status: "warn", detail: "avviker" },
          { id: "b", label: "Salg", status: "pass" },
        ]}
      />,
    );
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Beregningen er endret"]);
    expect(screen.getByText(/1 kontroll stemmer, 2 kontroller har en merknad/)).toBeInTheDocument();
  });

  it("does not say what stands in the open once more in the list under it", async () => {
    show(<ChecksSummary checks={[{ id: "a", label: "Salg", status: "fail", detail: "Totalen avviker" }, { id: "b", label: "Timer", status: "pass" }]} />);
    await userEvent.setup().click(screen.getByRole("button", { name: /stemmer/ }));
    expect(screen.getAllByText("Salg")).toHaveLength(1);
    expect(screen.getByText("Timer")).toBeInTheDocument();
  });

  it("does not say that all is well without a word of the rows that found no match", () => {
    const link = { id: "link_1", label: "Kobling", status: "pass" as const, missing: 3 };
    const sales = { id: "a", label: "Salg", status: "pass" as const };
    expect(checksSummary("nb", [sales, link], [])).toBe("Begge kontrollene stemmer. 3 rader står igjen uten det de hører til.");
    expect(checksSummary("nb", [sales, link, { ...sales, status: "warn" }], [])).toBe("2 kontroller stemmer, 1 kontroll har en merknad, 3 rader står igjen uten det de hører til.");
    expect(checksSummary("nb", [sales], [])).toBe("Kontrollen stemmer.");
  });

  it("has the one that needs a look first, and says when a few rows are missing", () => {
    show(
      <ChecksList
        checks={[
          { id: "a", label: "Salg", status: "pass" },
          { id: "link_1", label: "Kobling", status: "pass", detail: "1 016 av 1 019 rader fant treff.", missing: 3 },
          { id: "metric_each", label: "Per drill", status: "warn", detail: "salg stemmer med kilden. Frakt er ikke kontrollert" },
        ]}
      />,
    );
    const lines = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(lines).toEqual(["Per drillSalg stemmer med kilden. Frakt er ikke kontrollert", "Kobling3 står igjen1 016 av 1 019 rader fant treff.", "SalgStemmer"]);
  });
});

describe("what the language model took for granted", () => {
  const of = { assumptions: ["Fakturaer uten mva."], steps: ["Summerer fakturaene."] };

  it("stands on its own with one line, for an answer it planned", async () => {
    show(<Assumed of={{ ...of, origin: "model" }} />);
    expect(screen.getByText("Claude har tatt noen valg for å svare. Spør du igjen, kan svaret bli litt annerledes.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Forutsetninger" }));
    expect(screen.getByText("Fakturaer uten mva.")).toBeInTheDocument();
  });

  it.each(["playbook:revenue_per_month", "ready", "by_hand", null])("is not said of %s", (origin) => {
    const { container } = show(<Assumed of={{ ...of, origin }} />);
    expect(container.textContent).toBe("");
  });

  it("is not said to have set up what a person put together", () => {
    show(<Method of={{ ...of, origin: "by_hand" }} />);
    expect(screen.queryByText(/ferdig spørsmål|kunstig intelligens/)).toBeNull();
    expect(screen.getByText("Fakturaer uten mva.")).toBeInTheDocument();
  });
});

it("does not call the checks a check of the number of one day", () => {
  const checks = [{ id: "control_books", label: "Bøkene", status: "pass" }] as any;
  expect(checksSummary("nb", checks, ["regnskapet"], true)).toBe("Kontrollert mot regnskapet. Kontrollen stemmer. De dekker alle datoer i kilden.");
  expect(checksSummary("nb", checks, ["regnskapet"])).toBe("Kontrollert mot regnskapet. Kontrollen stemmer.");
});
