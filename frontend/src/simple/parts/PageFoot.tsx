import { Children, type ReactNode } from "react";
import { useCopy, useEngineerLink } from "../context";
import type { StringId } from "../strings";
import Link from "./Link";
import LookLink from "./LookLink";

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

/**
 * The foot of the front page: what is seldom needed. With `groups` the links
 * stand under their names, the page's own first and havn's setup last;
 * without, the setup links are one line.
 */
export default function PageFoot({ children, groups }: { children?: ReactNode; groups?: FootGroup[] }) {
  const { t } = useCopy();
  const engineer = useEngineerLink();
  const setup = [
    <Link key="settings" className="sv-textlink" href="/simple/settings">
      {t("settings.title")}
    </Link>,
    <LookLink key="look" />,
    engineer && (
      <Link key="engineer" className="sv-textlink" href="/">
        {t("nav.engineer")}
      </Link>
    ),
  ];
  return (
    <footer className="sv-foot">
      {children}
      {groups ? (
        <nav className="sv-foot-groups" aria-label={t("foot.more")}>
          {groups.map((group) => (
            <Group key={group.label} {...group} />
          ))}
          <Group label="foot.setup" links={setup} />
        </nav>
      ) : (
        <p className="sv-foot-links sv-foot-last">{setup}</p>
      )}
    </footer>
  );
}
