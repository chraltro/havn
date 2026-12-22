import { useCopy } from "../context";
import type { Check } from "../types";
import Mark from "./Mark";

export default function ChecksList({ checks }: { checks: Check[] }) {
  const { t } = useCopy();
  if (!checks.length) return <p className="sv-small">{t("checks.none")}</p>;
  return (
    <ul className="sv-rows sv-checks">
      {checks.map((c) => (
        <li key={c.id}>
          <Mark tone={c.status} />
          <span className="sv-check-label">{c.label}</span>
          <span className="sv-check-word">{t(`check.${c.status}`)}</span>
          {c.detail && <span className="sv-check-detail">{c.detail}</span>}
        </li>
      ))}
    </ul>
  );
}
