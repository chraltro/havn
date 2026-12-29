import { act, cleanup, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Headline, NotLoaded } from "../types";
import { isMine, markMine, markRead, markUnread, wasRead } from "../mine";
import { LOOK_EVERY_MS, useYesterday } from "../useYesterday";
import { Names } from "../parts/Opening";
import Late from "../parts/Late";
import Over from "../parts/Over";
import { show } from "./helpers";

const server = vi.hoisted(() => ({ loadYesterday: vi.fn(), yesterday: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<typeof import("../api")>()), simple: server }));

const late = (over: Partial<NotLoaded> = {}) => ({ day: "2026-12-28", at: "2026-12-29T06:00:00", loading: false, starts: true, ...over }) as NotLoaded;

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  localStorage.clear();
});

it("loads yesterday once when the page is opened, and tells when it is there", async () => {
  server.loadYesterday.mockResolvedValue({ loading: true });
  server.yesterday.mockResolvedValueOnce({ loading: true }).mockResolvedValueOnce({ loading: false });
  const [began, done] = [vi.fn(), vi.fn()];
  const { rerender } = renderHook(({ of }) => useYesterday(of, began, done), { initialProps: { of: late() } });
  await act(async () => {});
  expect(began).toHaveBeenCalledTimes(1);
  rerender({ of: late({ loading: true }) });
  await act(() => vi.advanceTimersByTimeAsync(LOOK_EVERY_MS));
  expect(done).not.toHaveBeenCalled();
  await act(() => vi.advanceTimersByTimeAsync(LOOK_EVERY_MS));
  expect(done).toHaveBeenCalledTimes(1);
  // It did not help, and the page does not go on trying.
  rerender({ of: late() });
  await act(async () => {});
  expect(server.loadYesterday).toHaveBeenCalledTimes(1);
});

it("starts nothing for somebody who may not load", async () => {
  renderHook(() => useYesterday(late({ starts: false }), vi.fn(), vi.fn()));
  await act(async () => {});
  expect(server.loadYesterday).not.toHaveBeenCalled();
});

it("says which day is on its way", () => {
  show(<Late of={late({ loading: true })} />);
  expect(screen.getByRole("status")).toHaveTextContent("Henter 28. desember");
});

it("an answer that is worked out again is not read", () => {
  markMine("ws_1");
  markRead("ws_1");
  expect([isMine("ws_1"), wasRead("ws_1")]).toEqual([true, true]);
  markUnread("ws_1");
  expect([isMine("ws_1"), wasRead("ws_1")]).toEqual([true, false]);
});

it("names with a long word get more of the width", () => {
  const of = (label: string) => ({ rows: [{ label, value: 1, text: "1 kr" }], about: null }) as unknown as NonNullable<Headline["opening"]>;
  const list = (label: string) => show(<Names of={of(label)} label="Liste" />).container.querySelector(".sv-opening-list")!;
  expect(list("5400 Arbeidsgiveravgift")).toHaveAttribute("data-long");
  expect(list("6100 Frakt og transport ved salg")).not.toHaveAttribute("data-long");
});

it("the time stands in words, and is changed there", async () => {
  const pick = vi.fn();
  const time = { id: "this_year", label: "I år", choices: [{ id: "this_year", label: "I år" }, { id: "last_year", label: "I fjor" }] };
  const { rerender } = show(<Over time={time as never} pick={pick} />);
  await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).selectOptions(screen.getByRole("combobox"), "I fjor");
  expect(pick).toHaveBeenCalledWith("last_year");
  rerender(<Over time={time as never} />);
  expect(screen.queryByRole("combobox"), "a reader of a link only reads it").toBeNull();
  expect(screen.getByText("I år")).toBeInTheDocument();
});
