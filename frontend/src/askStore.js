import { useSyncExternalStore } from "react";
import { api } from "./api";

/*
 * The conversation on the Ask page. It lives outside the page, so that it is
 * there when somebody comes back from another tab, and an answer that comes
 * while they are away lands in it. Which one it is stands in sessionStorage,
 * which a logout empties: the next person does not get it.
 */

const OPEN = "havn_ask_conversation";
const DRAFT = "havn_ask_draft";
const EMPTY = { id: null, turns: [], busy: false };

let state = EMPTY;
const listeners = new Set();

function set(next) {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
}

const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
const put = (key, value) => (value ? sessionStorage.setItem(key, value) : sessionStorage.removeItem(key));

export const draft = () => sessionStorage.getItem(DRAFT) || "";
export const keepDraft = (text) => put(DRAFT, text);

/** Start over. The one before is in the list of earlier ones. */
export function startOver() {
  put(OPEN, null);
  state = EMPTY;
  listeners.forEach((l) => l());
}

/** The numbers of a kept answer are read again, as this person may read them now. */
async function readAgain(id, i) {
  const at = (patch) => {
    if (state.id === id) set({ turns: state.turns.map((t, k) => (k === i ? { ...t, ...patch } : t)) });
  };
  at({ reading: true, failed: null });
  try {
    const r = await api.runQuery(state.turns[i].answer.sql);
    at({ reading: false, answer: { ...state.turns[i].answer, result: { columns: r.columns, rows: r.rows, column_types: r.column_types, truncated: r.truncated } } });
  } catch (e) {
    at({ reading: false, failed: e.message });
  }
}

export const showNumbers = (i) => readAgain(state.id, i);

/** Open one from the list, with the numbers of its last answer. */
export function open(conversation) {
  put(OPEN, conversation.id);
  set({ id: conversation.id, turns: conversation.turns, busy: false });
  const last = conversation.turns.length - 1;
  if (conversation.turns[last]?.answer?.status === "answered") readAgain(conversation.id, last);
}

/** When the page opens: what is there, or what this tab had before it was loaded again. */
export function comeBack() {
  const wanted = sessionStorage.getItem(OPEN);
  if (state.id === wanted) return;
  state = EMPTY;
  listeners.forEach((l) => l());
  if (!wanted) return;
  api.getAskConversations()
    .then((r) => {
      const found = r.conversations.find((c) => c.id === wanted);
      if (found && !state.id) open(found);
    })
    .catch(() => {});
}

export async function ask(question, options = {}) {
  const history = state.turns
    .filter((t) => t.answer && t.answer.status !== "error")
    .map((t) => ({ question: t.question, spec: t.answer.spec || null }))
    .slice(-10);
  const id = state.id || newId();
  const i = state.turns.length;
  put(OPEN, id);
  set({ id, busy: true, turns: [...state.turns, { question, answer: null }] });
  const land = (answer) => {
    if (state.id === id) set({ busy: false, turns: state.turns.map((t, k) => (k === i ? { ...t, answer } : t)) });
  };
  try {
    land(await api.ask(question, history, { ...options, conversation: id }));
  } catch (e) {
    land({ status: "error", error: e.message });
  }
}

const subscribe = (l) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
const now = () => state;

export const useAskConversation = () => useSyncExternalStore(subscribe, now);
