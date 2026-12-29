import { useCopy } from "../context";
import { checkSaid, worstFirst } from "../summary";
import type { Check } from "../types";
import Mark from "./Mark";

export default function ChecksList({ checks }: { checks: Check[] }) {
  const { t } = useCopy();
  if (!checks.length) return <p className="sv-small">{t("checks.none")}</p>;
  return (
    <ul className="sv-rows sv-checks">
      {worstFirst(checks).map((c) => {
        const { label, detail } = checkSaid(c);
        return (
          <li key={c.id}>
            <Mark tone={c.missing ? "warn" : c.status} />
            <span className="sv-check-label">{label}</span>
            {/* A note has said what it is about; a mark in the margin is enough. */}
            {(c.status !== "warn" || c.left) && <span className="sv-check-word">{c.missing ? t("check.missing", { count: c.missing }) : t(`check.${c.status}`)}</span>}
            {detail && <span className="sv-check-detail">{detail}</span>}
          </li>
        );
      })}
    </ul>
  );
}
