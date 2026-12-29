import { useEffect, useState } from "react";
import { api } from "./api";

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
