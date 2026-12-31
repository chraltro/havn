import { useCallback, useEffect, useRef, useState } from "react";
import { simple, StatusError } from "./api";
import { doLater, doNow, takeBack } from "./later";
import { markCancelled, markMine } from "./mine";
import type { Payload } from "./types";

// Quicker than `poll_ms`: work that is already done by now never needs its
// progress screen (Wizard holds that back for 300 ms).
export const FIRST_POLL_MS = 200;
export const BACKOFF_MS = [2000, 5000];
/** How often a result asks for the text about it, and for how long: after that it stands without. */
const TEXT_EVERY_MS = 1200;
const TEXT_FOR_MS = 90_000;

/** How long and how often a cancel that did not get through is sent again. */
export const TELL_EVERY_MS = 5000;
const TELL_FOR = 120;

/** Stop the work on the server as soon as it can be reached, also after the page is left. */
function tellLater(id: string, tries = TELL_FOR) {
  setTimeout(() => {
    simple.cancel(id).catch((e) => {
      if (!(e instanceof StatusError) && tries > 1) tellLater(id, tries - 1);
    });
  }, TELL_EVERY_MS);
}

let seed: Payload | null = null;

/** Hand over a session just created, so its page opens on the first step without loading it again. */
export function seedSession(payload: Payload) {
  seed = payload;
}

export type Answered = { values?: unknown; text?: string | null };
export type Send = (action: string, values?: unknown | (() => Answered), text?: string | null) => void;

export interface Wizard {
  view: Payload | null;
  /** An answer is on its way: every action is disabled. */
  sending: boolean;
  fieldErrors: Record<string, string>;
  /** The last request did not reach the server. `retry` sends it again. */
  offline: boolean;
  retry: () => void;
  /** The session does not exist, or belongs to someone else. */
  gone: boolean;
  /** A refusal in the server's words (403). */
  refused: string | null;
  /**
   * Answer the step. `values` may be a function that reads the form: sending
   * again after a lost connection then sends what stands there by then.
   */
  send: Send;
  cancel: () => void;
  /** Cancelled here, while the server could not be told. */
  left: boolean;
  /** Take back a cancel that has not been carried out yet; null when there is none. */
  undo: (() => void) | null;
}

export function useWizard(id: string): Wizard {
  const [view, setView] = useState<Payload | null>(() => (seed?.session.id === id ? seed : null));
  useEffect(() => markMine(id), [id]);
  const [sending, setSending] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [offline, setOffline] = useState(false);
  const [gone, setGone] = useState(false);
  const [left, setLeft] = useState(false);
  const [stopping, setStopping] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const again = useRef<(() => void) | null>(null);
  const busy = useRef(false);
  const offlineNow = useRef(offline);
  offlineNow.current = offline;
  const current = useRef(view);
  current.current = view;

  // The payload is for the first screen only. Coming back to this session
  // later must load it: other steps may have been answered since.
  useEffect(() => {
    if (seed?.session.id === id) seed = null;
  }, [id]);

  const show = useCallback((next: Payload) => {
    const now = current.current;
    // A poll that left before the last answer came back must not bring the old step back.
    if (now && now.session.id === next.session.id && next.session.revision < now.session.revision) return;
    if (now?.step.id !== next.step.id) setFieldErrors({});
    current.current = next;
    setView(next);
  }, []);

  useEffect(() => {
    if (current.current?.session.id === id) return;
    let stopped = false;
    setGone(false);
    simple.session(id).then(
      (p) => {
        if (stopped) return;
        setOffline(false);
        current.current = null;
        show(p);
      },
      (e) => {
        if (stopped) return;
        if (e instanceof StatusError) setGone(true);
        else {
          again.current = () => setAttempt((n) => n + 1);
          setOffline(true);
        }
      },
    );
    return () => {
      stopped = true;
    };
  }, [id, attempt, show]);

  const sessionId = view?.session.id;
  const pending = !!view?.step.pending;
  const stepId = view?.step.id;
  useEffect(() => {
    if (!pending || !sessionId) return;
    let stopped = false;
    let fails = 0;
    let asked = 0;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      clearTimeout(timer);
      const mine = ++asked;
      try {
        const p = await simple.session(sessionId);
        if (stopped || mine !== asked) return;
        fails = 0;
        setOffline(false);
        show(p);
        if (p.step.pending) timer = setTimeout(poll, p.step.poll_ms || 800);
      } catch (e) {
        if (stopped || mine !== asked) return;
        if (e instanceof StatusError) {
          setGone(true);
          return;
        }
        again.current = poll;
        setOffline(true);
        timer = setTimeout(poll, BACKOFF_MS[Math.min(fails, BACKOFF_MS.length - 1)]);
        fails += 1;
      }
    };
    timer = setTimeout(poll, FIRST_POLL_MS);
    // A phone that has been locked, or has its network back, does not wait for the next turn.
    const awake = () => document.visibilityState !== "hidden" && poll();
    window.addEventListener("online", awake);
    document.addEventListener("visibilitychange", awake);
    return () => {
      stopped = true;
      clearTimeout(timer);
      window.removeEventListener("online", awake);
      document.removeEventListener("visibilitychange", awake);
    };
  }, [sessionId, stepId, pending, show]);

  // The number is shown before the text about it is written, and the text comes on by itself.
  const writing = !!view?.step.props?.writing;
  useEffect(() => {
    if (!writing || !sessionId) return;
    const since = Date.now();
    const done = () => {
      const now = current.current;
      if (now?.step.props?.writing) show({ ...now, step: { ...now.step, props: { ...now.step.props, writing: false } } });
    };
    const timer = setInterval(() => {
      if (Date.now() - since > TEXT_FOR_MS) return done();
      if (!busy.current) simple.session(sessionId).then(show, () => {});
    }, TEXT_EVERY_MS);
    return () => clearInterval(timer);
  }, [writing, sessionId, stepId, show]);

  const post = useCallback(
    async (call: () => Promise<Payload>) => {
      if (busy.current) return;
      busy.current = true;
      setSending(true);
      setRefused(null);
      try {
        show(await call());
        setOffline(false);
      } catch (e) {
        if (e instanceof StatusError) {
          setOffline(false);
          if (e.status === 409 && e.body?.step) show(e.body);
          else if (e.status === 400) setFieldErrors(e.body?.field_errors ?? {});
          else if (e.status === 403) setRefused(e.message);
          else setGone(true);
        } else {
          // The answer may have arrived although the reply did not. Sending it
          // again is safe: the server answers a stale step id with the current step.
          again.current = () => post(call);
          setOffline(true);
        }
      } finally {
        busy.current = false;
        setSending(false);
      }
    },
    [show],
  );

  // What did not get through goes by itself when the network is back.
  const waits = offline && !pending;
  useEffect(() => {
    if (!waits) return;
    const now = () => document.visibilityState !== "hidden" && again.current?.();
    const timer = setInterval(now, BACKOFF_MS[1]);
    window.addEventListener("online", now);
    document.addEventListener("visibilitychange", now);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", now);
      document.removeEventListener("visibilitychange", now);
    };
  }, [waits]);

  const send = useCallback(
    (action: string, values?: unknown | (() => Answered), text?: string | null) => {
      const now = current.current;
      if (!now || now.step.pending) return;
      setFieldErrors({});
      post(() => {
        const a: Answered = typeof values === "function" ? values() : { values, text };
        return simple.answer(now.session.id, { step_id: now.step.id, action, values: a.values ?? {}, text: a.text ?? null });
      });
    },
    [post],
  );

  // Getting out never waits for the network, nor for something else that is on its way.
  const cancel = useCallback(() => {
    const now = current.current;
    if (!now) return;
    const { id: sid } = now.session;
    const out = () => {
      setLeft(true);
      tellLater(sid);
    };
    if (offlineNow.current) return out();
    if (now.session.kind === "new_question") {
      // A finger slips: the work goes on for as long as it can be taken back, and stops when the page is left.
      setStopping(sid);
      markCancelled(sid, true);
      doLater(sid, () => {
        setStopping(null);
        simple.cancel(sid).then(show, (e) => (e instanceof StatusError ? setGone(true) : out()));
      });
      return;
    }
    setSending(true);
    simple
      .cancel(sid)
      .then(show, (e) => (e instanceof StatusError ? setGone(true) : out()))
      .finally(() => setSending(false));
  }, [show]);
  useEffect(() => () => doNow(id), [id]);
  const undo = stopping
    ? () => {
        if (takeBack(stopping)) markCancelled(stopping, false);
        setStopping(null);
      }
    : null;

  const retry = useCallback(() => {
    again.current?.();
  }, []);

  return { view, sending, fieldErrors, offline, retry, gone, refused, send, cancel, left, undo };
}
