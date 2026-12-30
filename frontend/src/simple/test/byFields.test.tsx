import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import AskBox from "../parts/AskBox";
import Figure from "../pages/Figure";
import { serve, show } from "./helpers";

const number = (over: object) => ({ metric: "revenue", label: "Omsetning", description: null, used_in: null, splits: [], steps: ["month"], ...over });
const FIELD = number({
  metric: "fields:bronze.post:amount",
  label: "Beløp",
  group: "Tripletex, hovedbok",
  splits: [{ name: "account_name", label: "Kontonavn" }],
  dates: [
    { name: "posted", label: "Bokført" },
    { name: "due", label: "Forfall" },
  ],
});
const PREVIEW = { headline: null, names: [], names_as: [], table: { columns: [{ name: "x", type: "DOUBLE" }], rows: [[1]], row_count: 1, truncated: false } };

const api = (known: object[]) =>
  serve((at) => ({ body: at.includes("/numbers/fields") ? { numbers: [FIELD] } : at.includes("/preview") ? PREVIEW : { numbers: known } }));

describe("a figure from the fields of the sources", () => {
  it("shows what has been asked for, and the fields on request", async () => {
    const calls = api([number({})]);
    show(<Figure to={null} />);
    const list = await screen.findByLabelText("Tall");
    expect(within(list).getAllByRole("option")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Flere felt" }));
    expect(await within(list).findByRole("group", { name: "Tripletex, hovedbok" })).toBeInTheDocument();
    await userEvent.selectOptions(list, "fields:bronze.post:amount");
    // The date is asked for only where it matters.
    expect(screen.queryByLabelText("Dato")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Periode"), "month");
    await userEvent.selectOptions(screen.getByLabelText("Dato"), "due");
    await waitFor(() => expect(calls[calls.length - 1].body).toEqual({ metric: "fields:bronze.post:amount", split: null, step: "month", day: "due", only: [] }));
  });

  it("begins with the fields where nothing has been asked for", async () => {
    api([]);
    show(<Figure to={null} />);
    expect(await screen.findByLabelText("Tall")).toHaveValue("fields:bronze.post:amount");
  });
});

describe("the names a figure is split by", () => {
  it("says yes, no and empty, and keeps the ones that are ticked", async () => {
    const own = number({ splits: [{ name: "active", label: "Aktiv" }] });
    const calls = serve((at) => ({ body: at.includes("/preview") ? { ...PREVIEW, names: [true, false, null], names_as: ["Ja", "Nei", null] } : { numbers: [own] } }));
    show(<Figure to={null} />);
    await userEvent.selectOptions(await screen.findByLabelText("Delt på"), "active");
    expect(await screen.findByRole("checkbox", { name: "Ja" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Nei" })).toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "tom" }));
    await waitFor(() => expect(calls[calls.length - 1].body).toMatchObject({ split: "active", only: [true, false] }));
    await userEvent.click(screen.getByRole("checkbox", { name: "tom" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Nei" }));
    await waitFor(() => expect(calls[calls.length - 1].body).toMatchObject({ only: [true, null] }));
  });
});

describe("the way there from the front page", () => {
  it("stands by the question only when it is given one", () => {
    serve(() => ({ body: {} }));
    const { rerender } = show(<AskBox ready={[]} busy={false} onAsk={() => {}} />);
    expect(screen.queryByText("Sett sammen et tall selv")).toBeNull();
    rerender(
      <AskBox ready={[]} busy={false} onAsk={() => {}}>
        <a href="/simple/figure">Sett sammen et tall selv</a>
      </AskBox>,
    );
    expect(screen.getByRole("link", { name: "Sett sammen et tall selv" })).toBeInTheDocument();
  });
});
