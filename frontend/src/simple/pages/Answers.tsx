import { useCopy } from "../context";
import { when } from "../format";
import { readHome } from "../home";
import { wasCancelled } from "../mine";
import Disclosure from "../parts/Disclosure";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import { homeKey } from "../seen";
import type { Home } from "../types";
import { useLoad } from "./useLoad";

/** Lines that are pressed anywhere, with when it was at the end. */
function List({ lines }: { lines: { href: string; title: string; says?: string | null | false }[] }) {
  return (
    <ul className="sv-rows sv-options">
      {lines.map((a) => (
        <li key={a.href}>
          <Link className="sv-option sv-option-when" href={a.href}>
            <span className="sv-option-name">{a.title}</span>
            {a.says && <span className="sv-option-text">{a.says}</span>}
          </Link>
        </li>
      ))}
    </ul>
  );
}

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
      {saved.length > 0 && <List lines={saved.map((a) => ({ ...a, says: a.at && (a.loaded ? t("answers.loaded", { when: when(locale, a.at) }) : when(locale, a.at)) }))} />}
      {loose.length > 0 && (
        <div className="sv-folds">
          <Disclosure label={t("recent.unsaved_count", { count: loose.length })} open={!saved.length}>
            <List lines={loose.map((a) => ({ href: conversation(a.id!), title: a.text!, says: when(locale, a.at) }))} />
          </Disclosure>
        </div>
      )}
    </div>
  );
}
