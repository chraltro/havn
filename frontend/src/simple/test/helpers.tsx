import { afterEach, vi } from "vitest";
import { seen } from "../seen";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { LocaleContext } from "../context";
import type { Locale, Payload, Step } from "../types";
// Recorded from a running server: the sample company, one ready question, Norwegian.
import recorded from "./fixtures.json";

// The next test reads another server.
afterEach(() => seen.forget());

export const fixtures = recorded as unknown as Record<string, any>;

export const payload = (name: string): Payload => structuredClone(fixtures[name]);

export function makeStep(component: string, props: unknown, over: Partial<Step> = {}): Step {
  return {
    id: "st_1",
    state: "s",
    component,
    title: "Tittel",
    body: null,
    props,
    actions: [{ id: "continue", label: "Fortsett", kind: "primary" }],
    free_text: { enabled: false, placeholder: null },
    progress: null,
    pending: false,
    poll_ms: 0,
    error: null,
    ...over,
  };
}

export function show(ui: ReactElement, locale: Locale = "nb") {
  const wrap = (x: ReactElement) => <LocaleContext.Provider value={locale}>{x}</LocaleContext.Provider>;
  const r = render(wrap(ui));
  return { ...r, rerender: (x: ReactElement) => r.rerender(wrap(x)) };
}

type Reply = { status?: number; body: unknown } | Error;
export type Handler = (url: string, init: RequestInit) => Reply | Promise<Reply>;

/** Replace fetch. Returns the calls made, as "METHOD /path" with the parsed body, and what the page said it had before. */
export function serve(handler: Handler, remember = false) {
  // Another server: a page opened now is not to show first what an earlier one in the same test left.
  if (!remember) seen.forget();
  // The view in its look from before, unless the test says otherwise (boards.test.tsx).
  if (!localStorage.getItem("havn_simple_shape")) localStorage.setItem("havn_simple_shape", "before");
  const calls: { at: string; body: any; was?: any }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const path = String(url).replace(/^\/api/, "");
      const at = `${init.method ?? "GET"} ${path}`;
      const sent = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
      const { was, ...body } = sent && typeof sent === "object" ? sent : ({} as any);
      calls.push({ at, body: was ? body : sent, was });
      const reply = await handler(at, init);
      if (reply instanceof Error) throw reply;
      return new Response(JSON.stringify(reply.body), {
        status: reply.status ?? 200,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}
