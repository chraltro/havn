import { useEffect, useRef } from "react";

const KEPT = 100;

/**
 * What to hand a code editor as `value`, and the change handler to give it.
 *
 * The editor holds the text while someone types and reports every change upward. The page is
 * then a keystroke or more behind: it draws with the text of an earlier keystroke while later
 * ones have been typed already. Handing that text back makes the editor put it in place of what
 * was typed since, and on a slow machine letters go missing and change places. So text the
 * editor reported itself is never handed back: the value is `undefined` for it, which leaves the
 * editor alone. Text from anywhere else (a file opened, a reload, a format, an agent's edit) is
 * handed over as it is.
 *
 * `key` names what is being edited. Text for another key always counts as coming from outside.
 * Give the editor `defaultValue={content}` as well, for the times it starts from nothing.
 */
export function useTypedText(content, key, onChange) {
  const ref = useRef(null);
  if (ref.current === null) ref.current = { key, latest: null, reported: new Set() };
  const state = ref.current;
  const typedHere = state.key === key && state.reported.has(content);

  useEffect(() => {
    if (state.key !== key || !state.reported.has(content)) {
      // The editor now holds text it was given, and nothing typed is on its way.
      state.key = key;
      state.latest = content;
      state.reported = new Set();
    } else if (content === state.latest) {
      // The page has caught up, so no earlier keystroke can come back.
      state.reported = new Set([content]);
    }
  });

  const report = (text) => {
    const typed = text || "";
    if (state.key !== key) {
      state.key = key;
      state.reported = new Set();
    }
    state.latest = typed;
    state.reported.delete(typed);
    state.reported.add(typed);
    if (state.reported.size > KEPT) state.reported.delete(state.reported.values().next().value);
    onChange(typed);
  };
  return [typedHere ? undefined : content, report];
}
