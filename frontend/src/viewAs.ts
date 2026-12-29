/*
 * An administrator looks at a page of the simple view as somebody else sees
 * it. It holds in one tab, which was opened with `?as=` in its address, until
 * it is ended there. The server decides who may, and what is shown.
 */
const KEY = "havn_view_as";

const simple = () => /^\/simple(\/|$)/.test(window.location.pathname);

function take(): string | null {
  try {
    const query = new URLSearchParams(window.location.search);
    const said = query.get("as");
    if (said && simple()) {
      sessionStorage.setItem(KEY, said);
      query.delete("as");
      const rest = query.toString();
      window.history.replaceState(window.history.state, "", window.location.pathname + (rest ? `?${rest}` : "") + window.location.hash);
    }
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

const who = take();

/** Whom this tab looks as, ``role:viewer`` or ``user:kari``. Never in the engineer view. */
export const viewAs = (): string | null => (who && simple() ? who : null);

export function endViewAs() {
  sessionStorage.removeItem(KEY);
  window.location.reload();
}

/** The address of a page of the simple view as `said` sees it. */
export const asSeenBy = (path: string, said: string): string => `${path}?as=${encodeURIComponent(said)}`;
