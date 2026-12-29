import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

const moved = vi.fn();
vi.mock("../api", async (original) => ({ ...(await original<typeof import("../api")>()), simple: { moved: (...a: unknown[]) => moved(...a) } }));

const { default: Moved } = await import("../parts/Moved");

const OVERDUE = {
  slug: "overdue", title: "Forfalt per kunde", since: "2020-12-27T05:00:00Z", more: 0,
  columns: [{ name: "customer_name", type: "VARCHAR" }], total: [926552, 897527], rows: [["Aasen AS", 100000, 70975], ["Lie AS", null, 5]],
};

beforeEach(() => {
  localStorage.setItem("havn_simple_locale", "nb");
  moved.mockReset();
});

it("says before, now and the difference, and opens which lines", async () => {
  moved.mockResolvedValue({ moved: [OVERDUE] });
  render(<Moved answers={["overdue"]} />);
  const line = await screen.findByRole("button", { name: /Endret siden/ });
  expect(line.textContent!.replace(/\s/g, " ")).toMatch(/926 552.* før, 897 527.* nå \(.29 025\)\./);
  expect(moved).toHaveBeenCalledWith(["overdue"], false, "nb");
  await userEvent.click(line);
  const cells = screen.getAllByRole("row").map((r) => r.textContent!.replace(/\s/g, " "));
  expect(cells[0]).toContain("FørNåEndring");
  expect(cells[1]).toMatch(/Aasen AS100 000.*70 975.*.29 025/);
});

it("is silent when nothing has moved, and says so right after an update", async () => {
  moved.mockResolvedValue({ moved: [] });
  const { rerender, container } = render(<Moved answers={["a", "b"]} />);
  await vi.waitFor(() => expect(moved).toHaveBeenCalledTimes(1));
  expect(container).toBeEmptyDOMElement();
  rerender(<Moved answers={["a", "b"]} updates={1} />);
  expect(await screen.findByText("Ingen tall er endret.")).toHaveAttribute("role", "status");
  expect(moved).toHaveBeenLastCalledWith(["a", "b"], true, "nb");
});

it("counts the answers of a dashboard", async () => {
  moved.mockResolvedValue({ moved: [OVERDUE, { ...OVERDUE, slug: "b", title: "Omsetning", total: null }] });
  render(<Moved answers={["overdue", "b", "c"]} updates={1} />);
  await userEvent.click(await screen.findByRole("button", { name: /2 svar har andre tall enn/ }));
  expect(screen.getByRole("heading", { name: "Forfalt per kunde" })).toBeInTheDocument();
  expect(screen.getByText(/^Aasen AS: 29.025 mindre enn .*\. 1 annet tall er også endret\.$/)).toBeInTheDocument();
});

it("tells on the front page what moved in the first of them", async () => {
  moved.mockResolvedValue({ moved: [{ ...OVERDUE, unit: "kr", total: null, rows: [["Drill 18 V", -71325, -71076]] }, { ...OVERDUE, slug: "b" }] });
  render(<Moved answers={["overdue", "b", "c"]} brief />);
  expect((await screen.findByRole("button", { name: /Drill/ })).textContent!.replace(/\s/g, " ")).toMatch(/^Drill 18 V: 249 kr bedre enn .*\. Og 1 svar til\./);
});

it("names a month as a month, and says a share in percentage points", async () => {
  const month = { ...OVERDUE, unit: "%", total: null, columns: [{ name: "month", type: "TIMESTAMP" }], rows: [["2026-10-01 00:00:00", 34.47, 32.35]] };
  moved.mockResolvedValue({ moved: [month] });
  render(<Moved answers={["margin"]} />);
  expect((await screen.findByRole("button", { name: /oktober/i })).textContent).toMatch(/oktober 2026: 2,12 prosentpoeng mindre enn/i);
});

it("writes the amounts as the figure on the page is written, and in full when only øre moved", async () => {
  moved.mockResolvedValue({ moved: [{ ...OVERDUE, unit: "kr", total: [2997464.58, 2968439.58], rows: [] }] });
  const { unmount } = render(<Moved answers={["overdue"]} />);
  expect((await screen.findByRole("status")).textContent!.replace(/\s/g, " ")).toContain("2 997 465 kr før, 2 968 440 kr nå (−29 025).");
  unmount();
  moved.mockResolvedValue({ moved: [{ ...OVERDUE, unit: "kr", total: [2997464.58, 2997464.98], rows: [] }] });
  render(<Moved answers={["overdue"]} />);
  expect((await screen.findByRole("status")).textContent!.replace(/\s/g, " ")).toContain("2 997 464,58 kr før, 2 997 464,98 kr nå (+0,40).");
});
