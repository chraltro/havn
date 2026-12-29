import { useEffect, useState, type ReactNode } from "react";
import { BrandContext, type Brand } from "../charts/brand";
import { simple } from "../simple/api";

export interface SavedLook extends Brand {
  id: string;
  name: string;
}

export interface Looks {
  company: string | null;
  looks: SavedLook[];
  can: { save: boolean; company: boolean };
}

let asked: Promise<Looks | null> | null = null;
const waiting = new Set<(looks: Looks | null) => void>();

/** Asked for once for all that show it. A page is complete without it. */
const ask = () =>
  (asked ??= Promise.resolve()
    .then(() => simple.looks())
    .then(
    (got) => (Array.isArray(got?.looks) ? got : null),
    () => {
      asked = null;
      return null;
    },
  ));

/** What a change of them answers goes to everything that shows it. */
export function keepLooks(looks: Looks): Looks {
  asked = Promise.resolve(looks);
  waiting.forEach((tell) => tell(looks));
  return looks;
}

export const forgetLooks = () => {
  asked = null;
};

/** The saved looks, or null while they are on their way and where they cannot be read. */
export function useLooks(): Looks | null {
  const [looks, setLooks] = useState<Looks | null>(null);
  useEffect(() => {
    let there = true;
    waiting.add(setLooks);
    void ask().then((got) => there && setLooks(got));
    return () => {
      there = false;
      waiting.delete(setLooks);
    };
  }, []);
  return looks;
}

/** Gives every chart under it the company's colours. A dashboard puts its own over them. */
export default function CompanyBrand({ children }: { children: ReactNode }) {
  const looks = useLooks();
  return <BrandContext.Provider value={looks?.looks.find((l) => l.id === looks.company) ?? null}>{children}</BrandContext.Provider>;
}
