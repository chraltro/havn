import { Children, type ReactNode } from "react";
import { useCopy, useEngineerLink } from "../context";
import type { StringId } from "../strings";
import Disclosure from "./Disclosure";
import Link from "./Link";

/** Links that belong together, under one name. Entries that are not shown (false, null) are left out. */
export type FootGroup = { label: StringId; links: ReactNode };

function Group({ label, links }: FootGroup) {
  const { t } = useCopy();
  const shown = Children.toArray(links);
  if (!shown.length) return null;
  const id = `sv-foot-${label.replace(/\W/g, "-")}`;
  return (
    <div className="sv-foot-group">
      <p className="sv-foot-label" id={id}>
        {t(label)}
      </p>
      <ul className="sv-foot-list" aria-labelledby={id}>
        {shown.map((link, i) => (
          <li key={i}>{link}</li>
        ))}
      </ul>
    </div>
  );
}

interface Props {
  /** What there is to say before the links. */
  children?: ReactNode;
  groups?: FootGroup[];
  /** Stands with the settings. */
  setup?: ReactNode;
  /** One closed line, under a page that has something else to look at. */
  folded?: boolean;
}

/** The foot of the front page: what is seldom needed, each link under what it is for, and havn's own setup last. */
export default function PageFoot({ children, groups = [], setup, folded }: Props) {
  const { t } = useCopy();
  const engineer = useEngineerLink();
  const all = (
    <>
      {children}
      <nav className="sv-foot-groups" aria-label={t("foot.more")}>
        {groups.map((group) => (
          <Group key={group.label} {...group} />
        ))}
        <Group
          label="foot.setup"
          links={[
            <Link key="settings" className="sv-textlink" href="/simple/settings">
              {t("settings.title")}
            </Link>,
            setup,
            engineer && (
              <span key="engineer">
                <Link className="sv-textlink" href="/">
                  {t("nav.engineer")}
                </Link>{" "}
                <span className="sv-small">{t("nav.engineer_for")}</span>
              </span>
            ),
          ]}
        />
      </nav>
    </>
  );
  return <footer className="sv-foot">{folded ? <Disclosure label={t("foot.more")}>{all}</Disclosure> : all}</footer>;
}
