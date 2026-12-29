import React, { useEffect, useState } from "react";
import { clockOf } from "./runOrigin";

/** Time gone since `since` (ms on this computer's clock), counting. */
export default function Elapsed({ since, style }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [since]);
  return <span style={{ fontVariantNumeric: "tabular-nums", ...style }}>{clockOf((now - since) / 1000)}</span>;
}
