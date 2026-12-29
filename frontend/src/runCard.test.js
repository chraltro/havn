import { beforeEach, describe, expect, it } from "vitest";
import { afterLook, isPutAway, putAway } from "./runCard";

const failed = { key: "transform@17", status: "failed", failures: [{ name: "silver.a", error: "x" }, { name: "silver.b", error: "y" }] };
beforeEach(() => localStorage.clear());

describe("the card about a failed run", () => {
  it("stays away once it is put away, also after signing in again", () => {
    putAway(failed);
    sessionStorage.clear();
    expect(isPutAway(failed)).toBe(true);
    expect(isPutAway({ ...failed, key: "transform@18" })).toBe(false);
  });
  it("goes when all of it was put right, and not before", () => {
    const seen = afterLook(failed, ["silver.a", "silver.b"]);
    expect(afterLook(seen, ["silver.b"])).toBe(seen);
    expect(afterLook(seen, [])).toBe(null);
  });
  it("is left alone when the server lists none of it, or did not say", () => {
    expect(afterLook(failed, [])).toBe(failed);
    expect(afterLook({ ...failed, seen: true }, undefined)).toMatchObject({ seen: true });
    expect(afterLook(null, [])).toBe(null);
  });
});
