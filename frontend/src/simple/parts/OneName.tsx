import { useCopy } from "../context";
import { columnLabel } from "../strings";
import { measured } from "../format";
import type { OneName as Name } from "../types";
import Disclosure from "./Disclosure";
import Link from "./Link";

/** The numbers that share one name, for the same dates, and what keeps them apart. */
export function Apart({ name, own }: { name: Name; own?: string }) {
  const { locale, t } = useCopy();
  const beside = name.items.map((x) => x.value);
  return (
    <>
      {name.span && <p className="sv-small">{name.span}</p>}
      {name.items.length > 0 && (
        <ul className="sv-rows sv-same">
          {name.items.map((x) => (
            <li key={`${x.slug} ${x.label}`}>
              <span>
                {x.slug === own ? x.title : <Link href={`/simple/a/${encodeURIComponent(x.slug)}`}>{x.title}</Link>}
                <small>{[columnLabel(locale, x.label), x.from].filter(Boolean).join(", ")}</small>
              </span>
              <span className="sv-num">{measured(locale, x.value, name.unit, beside)}</span>
            </li>
          ))}
          {name.difference !== null && (
            <li>
              <span>{t("names.difference")}</span>
              <span className="sv-num">{measured(locale, name.difference, name.unit === "%" ? t("names.points") : name.unit, name.unit === "%" ? undefined : beside)}</span>
            </li>
          )}
        </ul>
      )}
      {name.why.map((x) => (
        <p key={x} className="sv-small">
          {x}
        </p>
      ))}
    </>
  );
}

/** Under the figures of a page: one line for each name that stands for more than one number. */
export default function OneName({ names, own }: { names?: Name[]; own?: string }) {
  const { t } = useCopy();
  if (!names?.length) return null;
  return (
    <div className="sv-same-names">
      {names.map((n) => (
        <Disclosure key={n.name} label={t("names.line", { name: n.name, count: n.count })} words={{ open: t("names.show"), close: t("names.hide") }}>
          <Apart name={n} own={own} />
        </Disclosure>
      ))}
    </div>
  );
}
