import { useCopy } from "../context";
import { Caveat } from "./Basis";
import Link from "./Link";

/** The caveat on a tile: one line that leads to the whole of it. Where nothing can be opened, all of it. */
export default function TileCaveat({ text, href }: { text?: string | null; href?: string | null }) {
  const { t } = useCopy();
  if (!text || !href) return <Caveat text={text} />;
  return (
    <p className="sv-caveat sv-caveat-line">
      <span title={text}>{text}</span>
      <Link className="sv-textlink" href={href}>
        {t("caveat.more")}
      </Link>
    </p>
  );
}
