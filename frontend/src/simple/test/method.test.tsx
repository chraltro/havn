import { afterEach, describe, expect, it } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import ChecksList from "../parts/ChecksList";
import ChecksSummary, { together } from "../parts/ChecksSummary";
import userEvent from "@testing-library/user-event";
import Method from "../parts/Method";
import { EngineerContext } from "../context";
import { show } from "./helpers";

afterEach(cleanup);

const openTables = () => userEvent.click(screen.getByRole("button", { name: /Excel, Power BI|^Leser fra$/ }));

const outside = { table: "gold.overdue_by_customer", file: "transform/gold/overdue by customer.sql" };

describe("where an answer is found outside the simple view", () => {
  it("names the table and how to connect, for everyone", async () => {
    show(<Method of={{ outside: { ...outside, file: null } }} />, "en");
    expect(screen.queryByText(/gold\./)).toBeNull();
    await openTables();
    expect(screen.getByText("The numbers are in the table gold.overdue_by_customer.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "How to connect" })).toHaveAttribute("href", "/simple/connect");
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
    await userEvent.setup().click(screen.getByRole("button", { name: /Noe stemte ikke først, og ble rettet/ }));
    expect(screen.getByText(line)).toBeInTheDocument();
  });
});

describe("the list of checks", () => {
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
    expect(lines).toEqual(["Per drillSalg stemmer med kilden. Frakt er ikke kontrollert", "Kobling3 mangler1 016 av 1 019 rader fant treff.", "SalgStemmer"]);
  });
});
