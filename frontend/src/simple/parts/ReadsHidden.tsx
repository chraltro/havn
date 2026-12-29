import { useCopy } from "../context";
import type { May } from "../types";
import Mark from "./Mark";

/** Whether somebody who may do this reads what is hidden from the others: an administrator, and whoever runs code in the engineer view. */
export const readsHidden = (may: May, code: boolean) => may === "connect" || (may === "ask" && code);

/** Said where the choice is made. Hiding a column holds for nobody it is said of here. */
export default function ReadsHidden({ may, code }: { may: May; code: boolean }) {
  const { t } = useCopy();
  if (!readsHidden(may, code)) return null;
  return (
    <p className="sv-line sv-note">
      <Mark tone="warn" />
      <span>{t(may === "connect" ? "settings.hidden_connect" : "settings.hidden_code")}</span>
    </p>
  );
}
