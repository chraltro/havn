import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import NewPassword from "./NewPassword";
import { matchRoute } from "../../simple/route";
import { serve, show } from "../../simple/test/helpers";

afterEach(() => window.history.replaceState(null, "", "/"));

describe("a link to a new password", () => {
  it("says who it is for, and sends the key and the new password together", async () => {
    window.history.replaceState(null, "", "/simple/new-password#abc");
    expect(matchRoute(window.location.pathname)).toEqual({ page: "new-password" });
    const calls = serve((_, sent) =>
      (sent as { password?: string })?.password ? { status: 429, body: { detail: "Rate limited" } } : { body: { username: "kari" } },
    );
    show(<NewPassword />);
    expect(await screen.findByText("Du logger inn som kari etterpå.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Nytt passord"), "kort{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Minst 8 tegn.");
    expect(calls).toHaveLength(1);
    await userEvent.type(screen.getByLabelText("Nytt passord"), " og langt nok{Enter}");
    await waitFor(() => expect(calls[1].body).toEqual({ key: "abc", password: "kort og langt nok" }));
  });

  it("says what to do when it no longer works", async () => {
    serve(() => ({ status: 410, body: { detail: "The link has been used or is too old" } }));
    show(<NewPassword />);
    expect(await screen.findByText("Lenken er brukt eller for gammel. Be administratoren om en ny.")).toBeInTheDocument();
  });
});
