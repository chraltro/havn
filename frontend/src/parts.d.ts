import type { ComponentType } from "react";

type Page = ComponentType<any> & { preload: () => Promise<unknown> };

export const together: {
  /** Pages of their own, outside both views: what the address looks like, and the page. */
  standalone?: { at: RegExp; ownLook: boolean; view: () => Promise<{ default: ComponentType<any> }> }[];
  SignIn?: Page;
  /** Pages of the engineer view, by the tab they are. */
  tabs?: Record<string, Page>;
  /** Sections of the Settings page, by the names in settingsSections.js. */
  settings?: Record<string, Page>;
  Reviews?: Page;
  ShareDialog?: Page;
  ViewAsDialog?: Page;
  BiConnectDialog?: Page;
  /** What a page of the simple view asks the server for first, by its name in route.ts. */
  simpleReads?: Record<string, Record<string, () => Promise<unknown>>>;
};
