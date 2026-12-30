import { $locale } from "./words";
import { useEffect, useState } from "react";
import { api } from "./api";

/** How a currency is written beside an amount: "kr" for NOK. */
export function symbolOf(currency) {
  try {
    return new Intl.NumberFormat($locale(), { style: "currency", currency, currencyDisplay: "narrowSymbol" }).formatToParts(0).find((p) => p.type === "currency").value;
  } catch {
    return "";
  }
}

/** The currency of the project's amounts, or null while nobody has said and the accounts do not say. */
export function useProjectCurrency() {
  const [currency, setCurrency] = useState(null);
  useEffect(() => {
    let live = true;
    api.getCurrency()
      .then((c) => live && setCurrency(c.used))
      .catch(() => {}); // The amount is then shown without one.
    return () => { live = false; };
  }, []);
  return currency;
}
