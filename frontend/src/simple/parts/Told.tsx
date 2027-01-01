import { useCopy } from "../context";
import type { Told as Lines } from "../sourceTypes";
import Link from "./Link";

const PAGES = { cash: { href: "/simple/cash", label: "cash.title" } } as const;

/**
 * What a ready question says under its figure, and the way to the page that says more.
 * `said` where the lines are in the sentence above it, and `away` for a reader who has only this page.
 */
export default function Told({ of, className, said, away }: { of?: Lines | null; className: string; said?: boolean; away?: boolean }) {
  const { t } = useCopy();
  if (!of) return null;
  const page = !away && of.page && PAGES[of.page];
  return (
    <>
      {!said && <p className={className}>{of.lines.join(" ")}</p>}
      {page && (
        <p className={`${className} sv-noprint`}>
          <Link className="sv-textlink" href={page.href}>
            {t(page.label)}
          </Link>
        </p>
      )}
    </>
  );
}
