/** Copy the old way, which a page opened over plain http still has. */
function copyByCommand(text: string): boolean {
  const held = document.activeElement as HTMLElement | null;
  const field = document.createElement("textarea");
  field.value = text;
  field.readOnly = true;
  field.style.cssText = "position:fixed;top:0;left:0;opacity:0";
  // Inside an open dialog: focus outside one is taken back before the copy happens.
  (held?.closest("dialog,[role=dialog]") ?? document.body).append(field);
  field.focus({ preventScroll: true });
  field.select();
  let done = false;
  try {
    done = !!document.execCommand?.("copy");
  } catch {
    /* not copied */
  }
  field.remove();
  held?.focus?.({ preventScroll: true });
  return done;
}

/**
 * Copy `text`, and resolve to whether it was copied. When it was not, `from`
 * is left selected, so that the reader's own keys copy it.
 */
export async function copyText(text: string, from?: HTMLElement | null): Promise<boolean> {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* refused: the other way may still work */
  }
  if (copyByCommand(text)) return true;
  if (from instanceof HTMLInputElement) {
    from.focus();
    from.select();
  } else if (from) window.getSelection?.()?.selectAllChildren(from);
  return false;
}
