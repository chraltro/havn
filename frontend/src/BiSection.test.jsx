import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const biEndpoint = vi.fn();
const switchBiEndpoint = vi.fn();
vi.mock("./bi", () => ({ biEndpoint: () => biEndpoint(), switchBiEndpoint: (...a) => switchBiEndpoint(...a) }));

const { default: BiSection } = await import("./BiSection");

const off = { on: false, port: 5433, cert: "", key: "", fixed_by: null, postgres: { enabled: false } };
const local = { ...off, on: true, postgres: { enabled: true, local_only: true } };

beforeEach(() => {
  biEndpoint.mockReset().mockResolvedValue(off);
  switchBiEndpoint.mockReset().mockResolvedValue(local);
});

describe("the switch for Power BI and Tableau", () => {
  it("is off, says that it opens a port, and says who gets in when it is on", async () => {
    render(<BiSection sec={{}} />);
    expect(await screen.findByText(/Off\. No port is open/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Port"), { target: { value: "6000" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText(/for programs on this machine only/)).toBeInTheDocument();
    expect(switchBiEndpoint).toHaveBeenCalledWith({ on: true, port: 6000, cert: "", key: "" });
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    switchBiEndpoint.mockResolvedValue(off);
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByText(/No port is open/)).toBeInTheDocument();
  });

  it("says why it could not, and is not offered where the command line decides", async () => {
    switchBiEndpoint.mockRejectedValue(new Error("could not listen on 127.0.0.1:5433"));
    const { unmount } = render(<BiSection sec={{}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Turn on" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("could not listen");
    unmount();
    biEndpoint.mockResolvedValue({ ...local, fixed_by: "The port was given when the server was started" });
    render(<BiSection sec={{}} />);
    expect(await screen.findByText(/given when the server was started/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
