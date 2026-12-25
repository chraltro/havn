import { useCopy } from "../context";
import { checksSummary } from "../summary";
import type { Check } from "../types";
import ChecksList from "./ChecksList";
import Disclosure from "./Disclosure";
import Mark from "./Mark";

// An open line is read by everybody; which accounts a check adds up is for those who open the list.
const ACCOUNTS = /\s*\((?:konto|accounts?)\b[^)]*\)/i;

interface Props {
  checks: Check[];
  /** What the controls that agree were read from. */
  against?: string[];
  /** Said in place of the count: being checked now, or not checked since the last update. */
  state?: "running" | "stale" | null;
}

/** One line about the checks. Whatever did not pass stands in the open above it. */
export default function ChecksSummary({ checks, against = [], state }: Props) {
  const { locale, t } = useCopy();
  if (!checks.length || state)
    return (
      <p className="sv-line sv-unchecked">
        <Mark tone="wait" />
        <span>{t(state ? `checks.${state}` : "checks.none")}</span>
      </p>
    );
  const open = checks.filter((c) => c.status !== "pass").map((c) => ({ ...c, label: c.label.replace(ACCOUNTS, "") }));
  return (
    <>
      {open.length > 0 && <ChecksList checks={open} />}
      <Disclosure label={checksSummary(locale, checks, against)} words={{ open: t("checks.show"), close: t("checks.hide") }}>
        <ChecksList checks={checks} />
      </Disclosure>
    </>
  );
}
