import { createContext, useContext, useMemo } from "react";
import type { ChartConfig } from "./types";

/** The look a page stands on, as engine/looks.py gives it: the company's, or the one a dashboard has chosen. */
export interface Brand {
  id?: string | null;
  name?: string;
  /** The colours somebody chose, up to eight. */
  colors?: string[];
  /** Eight for the series of a chart: those, and lighter and darker ones of them. */
  palette?: string[];
  background?: string;
  text?: string;
  accent?: string;
  /** A font by its name, and the letters that take its place where a machine does not have it. */
  font?: string;
  fallback?: string;
  amounts?: ChartConfig["amounts"];
}

export const BrandContext = createContext<Brand | null>(null);
export const useBrand = (): Brand | null => useContext(BrandContext);

/** `config` with the colours of the look, where nobody has chosen others for the chart. */
export function dressed<T extends ChartConfig>(config: T | null | undefined, brand: Brand | null | undefined): T | null | undefined {
  if (!brand?.palette?.length || (config?.palette && config.palette !== "default")) return config;
  return { ...config, palette: brand.palette, branded: true } as T;
}

export function useDressed<T extends ChartConfig>(config: T | null | undefined): T | null | undefined {
  const brand = useBrand();
  return useMemo(() => dressed(config, brand), [config, brand]);
}

/** Whether a unit is one of money, for a page that says how amounts are written. */
export const isMoney = (unit: string | null | undefined): boolean => !!unit && /^(kr\.?|[$€£]|[A-Z]{3})$/.test(unit.trim());
