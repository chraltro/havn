import { afterEach, describe, expect, it } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import { together } from "../parts/ChecksSummary";
import Method from "../parts/Method";
import { EngineerContext } from "../context";
import { show } from "./helpers";

afterEach(cleanup);

const outside = { table: "gold.overdue_by_customer", file: "transform/gold/overdue by customer.sql" };

describe("where an answer is found outside the simple view", () => {
  it("names the table and how to connect, for everyone", () => {
    show(<Method of={{ outside: { ...outside, file: null } }} />, "en");
    expect(screen.getByText("The numbers are in the table gold.overdue_by_customer.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "How to connect" })).toHaveAttribute("href", "/simple/connect");
    expect(screen.queryByText("Open the model in the engineer view")).toBeNull();
  });

  it("links the model for someone who may open the engineer view", () => {
    show(
      <EngineerContext.Provider value={true}>
        <Method of={{ outside }} />
      </EngineerContext.Provider>,
      "en",
    );
    expect(screen.getByRole("link", { name: "Open the model in the engineer view" })).toHaveAttribute(
      "href",
      "/build?file=transform%2Fgold%2Foverdue%20by%20customer.sql",
    );
  });

  it("keeps the model link from someone who may not, even when the file is known", () => {
    show(<Method of={{ outside }} />, "en");
    expect(screen.queryByText("Open the model in the engineer view")).toBeNull();
  });

  it("says nothing when the answer has no table", () => {
    show(<Method of={{ summary: "Sum of invoices." }} />, "en");
    expect(screen.queryByText("In Excel, Power BI and Tableau")).toBeNull();
  });
});

describe("what an answer reads", () => {
  const of = { sources: ["bronze.acc_ledger_posting", "landing.tripletex_a", "landing.tripletex_b"], read_from: ["Posteringene i regnskapet fra Tripletex", "Tripletex", "Tripletex"] };

  it("is said in words, once each, and the names of the tables are for those with the engineer view", () => {
    const { rerender } = show(<Method of={of} />);
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Posteringene i regnskapet fra Tripletex", "Tripletex"]);
    expect(screen.queryByText(/landing\./)).toBeNull();
    rerender(
      <EngineerContext.Provider value={true}>
        <Method of={of} />
      </EngineerContext.Provider>,
    );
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
});
