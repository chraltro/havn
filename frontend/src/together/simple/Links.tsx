import { simple } from "../../simple/api";
import { useCopy } from "../../simple/context";
import { when } from "../../simple/format";
import ActionBar from "../../simple/parts/ActionBar";
import { ButtonLink } from "../../simple/parts/Button";
import Heading from "../../simple/parts/Heading";
import Link from "../../simple/parts/Link";
import LinkList, { PAGES } from "./LinkList";
import LoadState from "../../simple/parts/LoadState";
import { pageKey } from "../../simple/seen";
import { useLoad } from "../../simple/pages/useLoad";

/** Everything that somebody outside can open, and for an administrator what those who sign in have opened lately. */
export default function Links() {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad(() => simple.links(locale), [locale], () => pageKey("links", locale));
  if (!data) return <LoadState failure={failure} retry={reload} />;
  return (
    <div className="sv-page">
      <Heading name={t("links.title")} />
      <section className="sv-section">
        <h2>{t("links.out")}</h2>
        <p className="sv-small">{t(data.links.length ? "links.text" : "links.none")}</p>
        <LinkList links={data.links} named onChange={(gone) => setData((now) => now && { ...now, links: now.links.filter((x) => x.id !== gone) })} />
      </section>
      {data.opened && (
        <section className="sv-section">
          <h2>{t("links.opened")}</h2>
          <p className="sv-small">{t(data.opened.length ? "links.opened_text" : "links.nobody")}</p>
          <ul className="sv-rows">
            {data.opened.map((page) => (
              <li key={page.kind + page.about}>
                <Link href={PAGES[page.kind] + encodeURIComponent(page.about)}>{page.title}</Link>
                <span className="sv-small sv-below">{page.people.map((p) => `${p.name} ${when(locale, p.at)}`).join(", ")}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <ActionBar>
        <ButtonLink href="/simple">
          {t("action.home")}
        </ButtonLink>
      </ActionBar>
    </div>
  );
}
