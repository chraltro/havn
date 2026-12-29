import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const listTokens = vi.fn();
const createToken = vi.fn();
const withdrawToken = vi.fn();
vi.mock("./api", () => ({ api: { listTokens: () => listTokens(), createToken: (...a) => createToken(...a), withdrawToken: (...a) => withdrawToken(...a) } }));

const { default: TokensSection } = await import("./TokensSection");

beforeEach(() => {
  listTokens.mockReset().mockResolvedValue([{ id: "t1", name: "Excel", created_at: "2026-12-01T10:00:00Z", expires_at: "2027-03-01T10:00:00Z" }]);
  createToken.mockReset().mockResolvedValue({ id: "t2", name: "nightly", token: "havn_token_abc" });
  withdrawToken.mockReset().mockResolvedValue({});
});

describe("tokens a person makes", () => {
  it("asks for the password and shows the token once", async () => {
    render(<TokensSection sec={{}} />);
    await screen.findByText("Excel");
    const make = screen.getByRole("button", { name: "Make token" });
    fireEvent.change(screen.getByLabelText("Token name"), { target: { value: " nightly " } });
    expect(make).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Your password"), { target: { value: "hemmelig-1" } });
    fireEvent.click(make);
    expect(await screen.findByLabelText("The token nightly")).toHaveValue("havn_token_abc");
    expect(createToken).toHaveBeenCalledWith("nightly", 90, "hemmelig-1");
    expect(screen.getByLabelText("Your password")).toHaveValue("");
  });

  it("withdraws one, and says why it could not", async () => {
    render(<TokensSection sec={{}} />);
    withdrawToken.mockRejectedValueOnce(new Error("You have no such token"));
    fireEvent.click(await screen.findByRole("button", { name: "Withdraw Excel" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You have no such token");
    listTokens.mockResolvedValue([]);
    fireEvent.click(screen.getByRole("button", { name: "Withdraw Excel" }));
    await waitFor(() => expect(screen.queryByText("Excel")).toBeNull());
    expect(withdrawToken).toHaveBeenLastCalledWith("t1");
  });
});
