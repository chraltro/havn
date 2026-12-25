import { useCopy } from "../context";
import { figures, period, signed } from "../format";
import type { Headline } from "../types";

/** Each part of a number in the two periods, and what it moved the number: the answer to "why". */
export default function Change({ headline }: { headline: Headline }) {
  const { locale, t } = useCopy();
  const c = headline.comparison!;
  if (!c.parts.length || c.change === null) return null;
  const words = { before: period(locale, c.previous_period, headline.grain), period: period(locale, c.period, headline.grain) };
  const write = figures(locale, c.parts.flatMap((p) => [p.from, p.to]));
  const effects = c.parts.every((p) => p.effect !== null);
  return (
    <section className="sv-section">
      <h2>{t("compare.title")}</h2>
      <div className="sv-table-scroll" role="region" aria-label={t("compare.title")} tabIndex={0}>
        <table className="sv-table sv-change">
          <thead>
            <tr>
              <th scope="col">{t("compare.part")}</th>
              <th scope="col" className="sv-num">{words.before}</th>
              <th scope="col" className="sv-num">{words.period}</th>
              {effects && (
                <th scope="col" className="sv-num">{t(headline.unit === "%" ? "compare.effect_points" : "compare.effect")}</th>
              )}
            </tr>
          </thead>
          <tbody>
            {c.parts.map((p) => (
              <tr key={p.label}>
                <th scope="row">{p.label}</th>
                <td className="sv-num">{write(p.from)}</td>
                <td className="sv-num">{write(p.to)}</td>
                {effects && <td className="sv-num">{signed(locale, p.effect!)}</td>}
              </tr>
            ))}
          </tbody>
          {effects && (
            <tfoot>
              <tr>
                <th scope="row" colSpan={3}>{t("compare.sum")}</th>
                <td className="sv-num">{signed(locale, c.change)}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      {effects && <p className="sv-small sv-hint">{t("compare.how", words)}</p>}
    </section>
  );
}
