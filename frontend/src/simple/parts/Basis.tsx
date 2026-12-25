/** How the number differs from what was asked. It stands at the number, never further down the page. */
export function Caveat({ text }: { text?: string | null }) {
  return text ? <p className="sv-caveat">{text}</p> : null;
}
