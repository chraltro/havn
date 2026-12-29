import { useCopy } from "../context";
import { addsUp, places } from "../../charts/rounding";
import { cellUnit, covered, figures, measured, difference } from "../format";
import type { Headline } from "../types";
import TableScroll from "./TableScroll";

interface Line {
  label: string;
  from: string;
  to: string;
  effect: number | null;
}

/** What moved the number between the two periods: the groups it is made of, then the parts it is worked out from. */
export default function Change({ headline }: { headline: Headline }) {
  const { locale, t } = useCopy();
  const c = headline.comparison!;
  if ((!c.parts.length && !c.groups?.length) || c.change === null) return null;
  const words = {
    before: covered(locale, c.previous_period, headline.grain, c.spans?.previous_period),
    period: covered(locale, c.period, headline.grain, c.spans?.period),
  };
  const write = figures(locale, c.parts.flatMap((p) => [p.from, p.to]));
  const beside = (c.groups ?? []).flatMap((g) => [g.from, g.to]).filter((v) => v !== null);
  const own = (v: number | null) => (v === null ? t("value.none") : measured(locale, v, cellUnit(headline.unit), beside));
  const groups: Line[] = (c.groups ?? []).map((g) => ({
    label: g.label ?? t("value.none"),
    from: own(g.from),
    to: own(g.to),
    effect: g.effect,
  }));
  if (c.rest) groups.push({ label: t("compare.rest", { count: c.rest.count }), from: "", to: "", effect: c.rest.effect });
  const parts: Line[] = c.parts.map((p) => ({ label: p.label, from: write(p.from), to: write(p.to), effect: p.effect }));
  const how = c.relative_to ? `${t("compare.how", words)} ${t("compare.how_relative", { part: c.relative_to })}` : t("compare.how", words);

  const table = (title: string, first: string, lines: Line[], note: string) => {
    const effects = lines.every((l) => l.effect !== null);
    const moved = [...lines.map((l) => l.effect), c.change].filter((v) => v !== null);
    const say = (v: number) => difference(locale, v, moved, headline.unit === "%" ? "points" : headline.unit);
    const apart = effects && !addsUp(moved.slice(0, -1), c.change!, places(moved, headline.unit === "%" ? "points" : headline.unit));
    return (
      <section className="sv-section">
        <h2>{title}</h2>
        <TableScroll label={title} columns={effects ? 4 : 3}>
          <table className="sv-table sv-change">
            <thead>
              <tr>
                <th scope="col">{first}</th>
                <th scope="col" className="sv-num">{words.before}</th>
                <th scope="col" className="sv-num">{words.period}</th>
                {effects && (
                  <th scope="col" className="sv-num">{t(headline.unit === "%" ? "compare.effect_points" : "compare.effect")}</th>
                )}
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.label}>
                  <th scope="row">{l.label}</th>
                  <td className="sv-num">{l.from}</td>
                  <td className="sv-num">{l.to}</td>
                  {effects && <td className="sv-num">{say(l.effect!)}</td>}
                </tr>
              ))}
            </tbody>
            {effects && (
              <tfoot>
                <tr>
                  <th scope="row" colSpan={3}>{t("compare.sum")}</th>
                  <td className="sv-num">{say(c.change!)}</td>
                </tr>
              </tfoot>
            )}
          </table>
        </TableScroll>
        {effects && <p className="sv-small sv-hint">{apart ? `${note} ${t("table.rounded")}` : note}</p>}
      </section>
    );
  };

  const names = (lines: { label: string }[]) => lines.map((l) => l.label.toLowerCase()).sort().join("\n");
  // Rent and power are both the groups and the parts of what the premises cost: one table says it.
  const same = groups.length > 0 && names(groups) === names(parts);

  return (
    <>
      {groups.length > 0 && table(t("compare.by", { by: (c.by ?? "").toLowerCase() }), c.by ?? "", groups, t("compare.how_by"))}
      {!same && parts.length > 0 && table(t("compare.title"), t("compare.part"), parts, how)}
    </>
  );
}
