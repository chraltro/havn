import { beforeEach, describe, expect, it, vi } from "vitest";
import { mayBuildHere, noteBranch, setBuildAsker } from "./sharedBuild";

const onBranch = { branch: "lonn", shared: true, sign_in: true };

describe("mayBuildHere", () => {
  beforeEach(() => { sessionStorage.clear(); });

  it("asks once for a branch that everybody would read", async () => {
    const ask = vi.fn(() => Promise.resolve(true));
    setBuildAsker(ask);
    noteBranch(onBranch);
    expect(await mayBuildHere()).toBe(true);
    expect(await mayBuildHere()).toBe(true);
    expect(ask).toHaveBeenCalledTimes(1);
    expect(ask.mock.calls[0][0]).toContain("lonn");
  });

  it("builds nothing after a no, and asks again", async () => {
    const ask = vi.fn(() => Promise.resolve(false));
    setBuildAsker(ask);
    noteBranch(onBranch);
    expect(await mayBuildHere()).toBe(false);
    expect(await mayBuildHere()).toBe(false);
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("does not ask on main, with a warehouse of its own, or on a machine of one's own", async () => {
    const ask = vi.fn();
    setBuildAsker(ask);
    for (const b of [null, { ...onBranch, shared: false }, { ...onBranch, sign_in: false }]) {
      noteBranch(b);
      expect(await mayBuildHere()).toBe(true);
    }
    expect(ask).not.toHaveBeenCalled();
  });
});
