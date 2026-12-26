import { useSyncExternalStore } from "react";
import { safeGetItem, safeSetItem } from "../safeStorage";
import type { Locale } from "./types";

/* The language somebody chose for themselves. Until then it is the project's. */
export const LANGUAGE_KEY = "havn_simple_locale";
export const LANGUAGES: { id: Locale; label: string }[] = [
  { id: "nb", label: "Norsk" },
  { id: "en", label: "English" },
];

const listeners = new Set<() => void>();

export const chosenLanguage = (): Locale | null => LANGUAGES.find((l) => l.id === safeGetItem(LANGUAGE_KEY))?.id ?? null;

export function chooseLanguage(next: Locale) {
  safeSetItem(LANGUAGE_KEY, next);
  listeners.forEach((f) => f());
}

export function useLanguage(project: Locale | undefined): Locale | undefined {
  const own = useSyncExternalStore((f) => {
    listeners.add(f);
    return () => listeners.delete(f);
  }, chosenLanguage);
  return own ?? project;
}
