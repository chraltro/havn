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

/** Every answer by its name: the ones that are saved, in words or not, and under them what this person has asked and not saved. */
export default function Answers() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<Home>(() => readHome(locale), [locale], () => homeKey(locale));
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const open = (data.recent ?? []).filter((a) => a.id && !wasCancelled(a.id));
  const loose = open.filter((a) => a.text && !a.kept);
  const conversation = (id: string) => `/simple/new/${encodeURIComponent(id)}`;
  const saved = [
    ...data.answers.map((a) => ({ href: `/simple/a/${encodeURIComponent(a.slug)}`, title: a.title, at: a.updated_at, loaded: true })),
    ...open.filter((a) => a.kept).map((a) => ({ href: conversation(a.id!), title: a.text ?? t(a.private ? "recent.private" : "recent.nameless"), at: a.at, loaded: false })),
  ];
  // With none in words among them they stand in the order the server gives them.
  if (saved.length > data.answers.length) saved.sort((a, b) => Date.parse(b.at ?? "") - Date.parse(a.at ?? "") || 0);
  return (
    <div className="sv-page">
      <Heading name={t("home.title")}>{saved.length ? undefined : t("home.no_answers_reader")}</Heading>
      {saved.length > 0 && (
        <ul className="sv-rows sv-recent">
          {saved.map((a) => (
            <li key={a.href}>
              <Link className="sv-textlink" href={a.href}>
                {a.title}
              </Link>
              {a.at && <span className="sv-small">{a.loaded ? t("answers.loaded", { when: when(locale, a.at) }) : when(locale, a.at)}</span>}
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
                <Link className="sv-textlink" href={conversation(a.id!)}>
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
