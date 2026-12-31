import { useMemo, useState } from "react";
import { Choose } from "../../charts/Held";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Locale } from "../types";

const USUAL = ["NOK", "SEK", "DKK", "EUR", "USD", "GBP"];

/** Every currency by its name, the usual ones first. */
export function currencies(locale: Locale): { id: string; label: string }[] {
  const names = new Intl.DisplayNames([locale], { type: "currency" });
  const said = (id: string) => ({ id, label: `${names.of(id)?.replace(/^./, (c) => c.toUpperCase())} (${id})` });
  const rest = Intl.supportedValuesOf("currency").filter((c) => !USUAL.includes(c));
  return [...USUAL.map(said), ...rest.map(said).sort((a, b) => a.label.localeCompare(b.label, locale))];
}

/** Asked once, under the first amount that nothing says the currency of. What is chosen holds for the whole workspace. */
export default function AskCurrency({ onSaved }: { onSaved: () => void }) {
  const { locale, t, why } = useCopy();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const all = useMemo(() => currencies(locale), [locale]);
  const choose = async (code: string) => {
    setBusy(true);
    setError(undefined);
    try {
      await simple.saveCurrency(code);
      onSaved();
    } catch (e) {
      setError(why(e));
      setBusy(false);
    }
  };
  return (
    <div className="sv-ask-currency sv-noprint">
      <label>
        <span className="sv-small">{t("currency.ask")}</span>
        <Choose className="sv-btn sv-btn-row" value="" disabled={busy} onChange={(e) => void choose(e.target.value)}>
          <option value="" disabled>
            {t("currency.choose")}
          </option>
          {all.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </Choose>
      </label>
      {error && (
        <p className="sv-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
