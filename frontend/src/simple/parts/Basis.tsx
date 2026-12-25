import { useCopy } from "../context";

/** What an answer takes for granted, one line each. */
export function Assumptions({ lines }: { lines?: string[] }) {
  const { t } = useCopy();
  if (!lines?.length) return null;
  return (
    <section className="sv-section">
      <h2>{t("answer.assumptions")}</h2>
      <ul className="sv-rows">
        {lines.map((line, i) => (
          <li key={i}>{line}</li>
        ))}
      </ul>
    </section>
  );
}

/** How the number differs from what was asked. It stands at the number, never further down the page. */
export function Caveat({ text }: { text?: string | null }) {
  return text ? <p className="sv-caveat">{text}</p> : null;
}
