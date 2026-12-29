import { useCopy } from "../context";
import { when } from "../format";
import { readHome } from "../home";
import { wasCancelled } from "../mine";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import { homeKey } from "../seen";
import type { Home } from "../types";
import { useLoad } from "./useLoad";

/** Every answer by its name: the ones that are saved, and under them what this person has asked and not saved. */
export default function Answers() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<Home>(() => readHome(locale), [locale], () => homeKey(locale));
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const loose = (data.recent ?? []).filter((a) => a.id && a.text && !wasCancelled(a.id));
  return (
    <div className="sv-page">
      <Heading name={t("home.title")}>{data.answers.length ? undefined : t("home.no_answers_reader")}</Heading>
      {data.answers.length > 0 && (
        <ul className="sv-rows sv-recent">
          {data.answers.map((a) => (
            <li key={a.slug}>
              <Link className="sv-textlink" href={`/simple/a/${encodeURIComponent(a.slug)}`}>
                {a.title}
              </Link>
              {a.updated_at && <span className="sv-small">{when(locale, a.updated_at)}</span>}
            </li>
          ))}
        </ul>
      )}
      {loose.length > 0 && (
        <section className="sv-section">
          <h2>{t("recent.unsaved")}</h2>
          <ul className="sv-rows sv-recent">
            {loose.map((a) => (
              <li key={a.id}>
                <Link className="sv-textlink" href={`/simple/new/${encodeURIComponent(a.id!)}`}>
                  {a.text}
                </Link>
                <span className="sv-small">{when(locale, a.at)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
