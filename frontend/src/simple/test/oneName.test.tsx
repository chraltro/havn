import { afterEach, expect, it, vi } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ChangedSince from "../parts/ChangedSince";
import OneName from "../parts/OneName";
import { show } from "./helpers";

const plain = (s: string | null | undefined) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("says in one line that a name is two numbers, and shows them for the same dates when asked", async () => {
  const user = userEvent.setup();
  const { container } = show(
    <OneName
      names={[
        {
          name: "Salg",
          count: 2,
          span: "oktober 2026",
          items: [
            { slug: "books", title: "Resultat", label: "Salgsinntekter", value: 1553616.11, from: "Tripletex (hovedboken)" },
            { slug: "shop", title: "Mot budsjett", label: "Faktisk salg (kr)", value: 896310.36, from: "Nettbutikken (ordrene)" },
          ],
          why: ["Tallene leses fra forskjellige steder."],
          difference: 657305.75,
          unit: null,
        },
      ]}
    />,
  );
  expect(screen.getByText("Salg står med 2 forskjellige tall.")).toBeInTheDocument();
  expect(screen.queryByText("Resultat")).toBeNull();
  await user.click(screen.getByRole("button", { name: /Se hvorfor/ }));
  expect(screen.getByRole("link", { name: "Mot budsjett" })).toHaveAttribute("href", "/simple/a/shop");
  expect(plain(container.textContent)).toMatch(/oktober 2026.*1 553 616.*Nettbutikken \(ordrene\)896 310Forskjell657 306Tallene leses/);
});

it("shows nothing where every name is one number", () => {
  const { container } = show(<OneName names={[]} />);
  expect(container.textContent).toBe("");
});

it("says that the words are about an older calculation, and offers new ones only to those who may ask", () => {
  const changed = { models: ["gold.x"], now: "Nå regnes det med konto 4300 og 6100.", ask: "Skriv på nytt" };
  show(<ChangedSince slug="x" changed={changed} can={false} />);
  expect(screen.getByText(/endret etter at dette ble skrevet.*konto 4300 og 6100/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});
