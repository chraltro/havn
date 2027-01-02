import type { ReactNode } from "react";
import { useCopy } from "../context";
import Heading from "./Heading";
import Link from "./Link";

interface Props {
  name: string;
  /** What the heading says when that is more than the name. */
  says?: ReactNode;
  /** The page is one of those behind the settings. */
  behind?: boolean;
  /** The one thing to do here. */
  children?: ReactNode;
  /** What went wrong with it. */
  problem?: string | null;
}

/** A page's name with the thing to do there beside it, where the eye already is. */
export default function PageTitle({ name, says, behind, children, problem }: Props) {
  const { t } = useCopy();
  return (
    <>
      {behind && (
        <Link className="sv-back" href="/simple/settings">
          {t("settings.title")}
        </Link>
      )}
      <div className="sv-titlerow sv-pagetitle">
        <Heading name={name}>{says}</Heading>
        {children && <div className="sv-pagedo">{children}</div>}
      </div>
      {problem && (
        <p className="sv-error" role="alert">
          {problem}
        </p>
      )}
    </>
  );
}
