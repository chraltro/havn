import { describe, it, expect, vi, afterEach } from "vitest";
import { api, readAhead, request } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("request() and a caller's abort", () => {
  it("rethrows a caller abort at once instead of retrying it as a timeout", async () => {
    // A retryable GET: before the fix the abort was read as a timeout and the
    // request fired again after the backoff, undoing the caller's cancel.
    const fetchMock = vi.fn((_url: string, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal!.addEventListener("abort", () =>
          reject(new DOMException("The operation was aborted.", "AbortError")),
        );
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const controller = new AbortController();
    const pending = api.columnReferences("silver.customers", "id", controller.signal);
    controller.abort();

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does not leave a listener on the caller's signal after the request settles", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ sites: [] }), { status: 200 })));
    const controller = new AbortController();
    const add = vi.spyOn(controller.signal, "addEventListener");
    const remove = vi.spyOn(controller.signal, "removeEventListener");

    await api.columnReferences("silver.customers", "id", controller.signal);

    expect(add).toHaveBeenCalledTimes(1);
    expect(remove).toHaveBeenCalledWith("abort", add.mock.calls[0][1]);
  });
});

describe("connectToStreamEvents", () => {
  it("keeps an event's name when its frame is split across reads", async () => {
    const encoder = new TextEncoder();
    // The "event:" line arrives in one chunk, its "data:" line in the next.
    const chunks = ["event: model_end\n", 'data: {"model": "gold.orders"}\n\n'];
    const body = new ReadableStream({
      start(controller) {
        for (const c of chunks) controller.enqueue(encoder.encode(c));
        controller.close();
      },
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(body, { status: 200 })));

    const events: Array<[string, Record<string, unknown>]> = [];
    const conn = api.connectToStreamEvents(0, (event, data) => events.push([event, data]));
    await conn.done;

    expect(events).toEqual([["model_end", { model: "gold.orders" }]]);
  });
});

describe("what is read before its page opens", () => {
  const answering = () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  };

  it("is taken over by the page, once", async () => {
    const fetchMock = answering();
    readAhead(["/ahead/one"]);
    readAhead(["/ahead/one"]);
    await request("/ahead/one");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await request("/ahead/one");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("is thrown away when something is changed or somebody else signs in, and asked again when it failed", async () => {
    const fetchMock = answering();
    readAhead(["/ahead/two"]);
    await request("/ahead/change", { method: "POST" });
    await request("/ahead/two");
    expect(fetchMock).toHaveBeenCalledTimes(3);

    readAhead(["/ahead/three"]);
    api.setToken(null);
    await request("/ahead/three");
    expect(fetchMock).toHaveBeenCalledTimes(5);

    fetchMock.mockImplementationOnce(async () => new Response("{}", { status: 503 }));
    readAhead(["/ahead/four"]);
    await expect(request("/ahead/four")).resolves.toEqual([]);
  });
});

describe("a server error", () => {
  const answer = (body: string, type: string) => vi.fn(async () => new Response(body, { status: 500, headers: { "Content-Type": type } }));

  it("is told at once when the server says what is wrong", async () => {
    const fetchMock = answer(JSON.stringify({ detail: "project.yml: memory_limit is 'nope'" }), "application/json");
    vi.stubGlobal("fetch", fetchMock);
    await expect(request("/home")).rejects.toThrow("memory_limit is 'nope'");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("waits for work that changes something, and not for a page", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = vi.fn((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
        init.signal!.addEventListener("abort", () => reject(new DOMException("stop", "AbortError")));
      }));
      vi.stubGlobal("fetch", fetchMock);
      let settled = "";
      request("/import/file", { method: "POST" }).catch(() => { settled += "import"; });
      request("/home", { retryable: false }).catch(() => { settled += "home"; });
      await vi.advanceTimersByTimeAsync(31_000);
      expect(settled).toBe("home");
      await vi.advanceTimersByTimeAsync(300_000);
      expect(settled).toBe("homeimport");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the settings of a dashboard", () => {
  it("are sent without what the simple view keeps there, which this page may have an old copy of", async () => {
    const fetched = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200, headers: { "content-type": "application/json" } }));
    await api.updateDashboard("d", { settings: { pages: [], simple_places: { w: { x: 1 } }, theme: "sea", own_colours: ["#123456"], front: "2020-12-27", front_dates: ["2020-12-01", "2020-12-24"], suggestions: [], simple: true } });
    expect(JSON.parse(String(fetched.mock.lastCall![1]!.body))).toEqual({ settings: { pages: [] } });
    fetched.mockRestore();
  });
});
