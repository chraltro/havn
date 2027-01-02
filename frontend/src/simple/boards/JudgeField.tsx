import { aboutOf } from "../../judge/cells";
import { useCopy } from "../context";
import Link from "../parts/Link";
import type { Home } from "../types";

/** The rows that wait for somebody to look at them: how many, and the way to them. */
export default function JudgeField({ lists }: { lists: NonNullable<Home["judge"]> }) {
  const { locale, t } = useCopy();
  return (
    <ul className="hb-extra">
      {lists.map((j) => (
        <li key={j.model}>
          <Link className="sv-tile hb-ink" href={`/simple/judge/${encodeURIComponent(j.model)}`}>
            <h2>{t("judge.front", { open: j.open })}</h2>
            {j.about && <p className="sv-small">{aboutOf(locale, j.about)}</p>}
          </Link>
        </li>
      ))}
    </ul>
  );
}
