import type { ReactNode } from "react";
import { useCopy, useEngineerLink } from "../context";
import Link from "./Link";
import LookLink from "./LookLink";

/** The last line of the front page: what is seldom needed. */
export default function PageFoot({ children }: { children?: ReactNode }) {
  const { t } = useCopy();
  const engineer = useEngineerLink();
  return (
    <footer className="sv-foot">
      {children}
      <p className="sv-foot-links sv-foot-last">
        <Link className="sv-textlink" href="/simple/settings">
          {t("settings.title")}
        </Link>
        <LookLink />
        {engineer && (
          <Link className="sv-textlink" href="/">
            {t("nav.engineer")}
          </Link>
        )}
      </p>
    </footer>
  );
}
