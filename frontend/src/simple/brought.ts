/// <reference types="vite/client" />
/* What a part for several people adds to the simple view (src/together/simple): links, people, Power BI. */
import type { ComponentType } from "react";

interface Brought {
  /** Pages, by the names in route.ts. */
  pages?: Record<string, ComponentType<any>>;
  ShowSomebody?: ComponentType<any>;
  ReportShare?: ComponentType<any>;
  OwnPassword?: ComponentType;
  People?: ComponentType<any>;
  /** The end of the settings: deleting everything, where the server can start over. */
  DeleteWorkspace?: ComponentType;
}

const found = Object.values(import.meta.glob<{ default: Brought }>("../together/simple/index.ts", { eager: true }))[0];

/** Asked when something is drawn: the files import each other, so it is not all there before. */
export const brought = (): Brought => found?.default ?? {};
