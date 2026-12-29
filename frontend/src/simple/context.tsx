import { createContext, useContext, useMemo } from "react";
import { problem } from "./problems";
import { tr, type StringId } from "./strings";
import type { Locale } from "./types";

export const LocaleContext = createContext<Locale>("nb");

export function useCopy() {
  const locale = useContext(LocaleContext);
  return useMemo(
    () => ({
      locale,
      t: (id: StringId, values?: Record<string, string | number>) => tr(locale, id, values),
      /** What went wrong, as a sentence for the reader. */
      why: (e: unknown) => problem(locale, e),
    }),
    [locale],
  );
}

/** Whether this account may open the engineer view. */
export const EngineerContext = createContext(false);
export const useEngineerLink = () => useContext(EngineerContext);

/** A page shown inside another, as it will look to somebody else: its title is not the title of the screen. */
export const InsideContext = createContext(false);

/** The element at the bottom of the window that holds the current screen's actions. */
export const BarContext = createContext<HTMLElement | null>(null);
