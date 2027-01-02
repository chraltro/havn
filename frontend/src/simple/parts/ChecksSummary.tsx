import { useCopy } from "../context";
import { checksSummary, worthSaying } from "../summary";
import type { Check } from "../types";
import ChecksList from "./ChecksList";
import Disclosure from "./Disclosure";
import Mark from "./Mark";

// An open line is read by everybody; which accounts a check adds up is for those who open the list.
const ACCOUNTS = /\s*\((?:konto|accounts?)\b[^)]*\)/i;

/** Notes with the same words are one line, which names what they are about. */
export function together(checks: Check[]): Check[] {
  const same = (c: Check) => checks.filter((o) => o.id.startsWith("metric_") && o.status === "warn" && c.status === "warn" && o.detail && o.detail === c.detail);
  return checks.flatMap((c) => {
    if (!c.id.startsWith("metric_") || c.status !== "warn" || !c.detail) return [c];
    const all = same(c);
    return all[0] === c ? [{ ...c, detail: `${c.detail}: ${all.map((o) => o.label).join(", ")}` }] : [];
  });
}

interface Props {
  checks: Check[];
  /** What the controls that agree were read from. */
  against?: string[];
  /** Said in place of the count: being checked now, or not checked since the last update. */
  state?: "running" | "stale" | null;
  /** What did not agree first, and what was done, a line for each. */
  mended?: string[];
  /** The page says itself what the checks do not test. */
  limits?: boolean;
  /** The number is of one stretch of time, and the checks of all of it. */
  part?: boolean;
}

/** One line about the checks. Whatever did not pass stands in the open above it. */
export default function ChecksSummary({ checks: found, against = [], state, mended = [], limits, part: ofTime }: Props) {
  const { locale, t } = useCopy();
  const checks = worthSaying(found);
  if (!checks.length || state)
    return (
      <p className="sv-line sv-unchecked">
        <Mark tone="wait" />
        <span>{t(state ? `checks.${state}` : "checks.none")}</span>
      </p>
    );
  // A part that is not checked is named; that its source is not, says the same once more.
  const part = checks.some((c) => c.id === "parts" && c.status === "warn");
  // What differs because the calculation was changed is one thing to know, and the rest of it is in the list.
  const changed = checks.find((c) => c.id === "calculation_changed");
  const open = changed ? [changed] : together(checks.filter((c) => c.status !== "pass" && !(part && c.id === "sources")).map((c) => ({ ...c, label: c.label.replace(ACCOUNTS, "") })));
  // What stands in the open is not said once more in the list under it.
  const said = new Set(changed ? [changed.id] : checks.filter((c) => c.status !== "pass" && !(part && c.id === "sources")).map((c) => c.id));
  return (
    <>
      {open.length > 0 && <ChecksList checks={open} />}
      <Disclosure label={[checksSummary(locale, checks, against, ofTime), mended.length > 0 && (mended.length === 1 ? t("checks.mended", { what: mended[0].split(/: |\.(?:\s|$)/)[0] }) : t("checks.mended_some", { count: mended.length }))].filter(Boolean).join(" ")} words={{ open: t("checks.show"), close: t("checks.hide") }} back>
        <ChecksList checks={checks.filter((c) => !said.has(c.id))} />
        {mended.length > 0 && (
          <ul className="sv-moved sv-small">
            {mended.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        )}
        {!limits && <p className="sv-small">{t("checks.not_tested")}</p>}
      </Disclosure>
    </>
  );
}
