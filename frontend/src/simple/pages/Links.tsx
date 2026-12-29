import { simple } from "../api";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import LinkList from "../parts/LinkList";
import LoadState from "../parts/LoadState";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

/** Everything that somebody outside can open. */
export default function Links() {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad(() => simple.links(locale), [locale], () => pageKey("links", locale));
  if (!data) return <LoadState failure={failure} retry={reload} />;
  return (
    <div className="sv-page">
      <Heading name={t("links.title")} />
      <p className="sv-lead">{t(data.links.length ? "links.text" : "links.none")}</p>
      <LinkList links={data.links} named onChange={(gone) => setData((now) => now && { links: now.links.filter((x) => x.id !== gone) })} />
      <ActionBar>
        <ButtonLink kind="primary" href="/simple">
          {t("action.home")}
        </ButtonLink>
      </ActionBar>
    </div>
  );
}
