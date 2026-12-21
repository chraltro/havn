import { useEffect, useState, type ReactNode } from "react";
import { PENDING_AFTER_MS } from "../motion";

/** Children after a wait long enough to notice, so a fast answer never flashes a waiting text. */
export default function Delayed({ children }: { children: ReactNode }) {
  const [due, setDue] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setDue(true), PENDING_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return due ? <>{children}</> : null;
}
