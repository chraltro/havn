/*
 * What each page asks for first, so that it can be asked for before the page
 * is on the screen: when somebody reaches for a link to it, and for the first
 * page while its code is still on the way, which is why this stays small.
 */
import { api } from "../api";
import { together } from "../parts";
import { judgements, LISTS, rowsKey } from "../judge/api";
import { simple } from "./api";
import { chosenPeriod, dashboardKey, dashboards, lastFront, listKey } from "./dashboards";
import { simpleConfig } from "./entry";
import { readHome } from "./home";
import { chosenLanguage } from "./language";
import { matchRoute, type Route } from "./route";
import { answerKey, homeKey, pageKey, readEarly } from "./seen";
import type { Locale } from "./types";

type Read = [key: string, load: () => Promise<unknown>];

/** What `route` reads as it opens, each under the name its page looks for it by. */
export function readsOf(route: Route, locale: Locale): Read[] {
  const page = (name: string, load: () => Promise<unknown>, id?: string | null): Read => [pageKey(name, locale, id), load];
  const board = (id: string): Read => [dashboardKey(id, chosenPeriod(id), locale), () => dashboards.get(id, chosenPeriod(id), locale)];
  const home: Read = [homeKey(locale), () => readHome(locale)];
  const list: Read = [listKey(locale), () => dashboards.list(locale)];
  const brought = together.simpleReads?.[route.page];
  if (brought) return Object.entries(brought).map(([name, load]) => page(name, load));
  switch (route.page) {
    case "home": {
      const front = lastFront();
      return [home, list, ...(front ? [board(front)] : [])];
    }
    case "answers":
      return [home];
    case "dashboards":
      return [list];
    case "dashboard":
    case "present":
      return [board(route.id)];
    case "answer":
      return [[answerKey(route.slug, locale), () => simple.getAnswer(route.slug, locale)]];
    case "sources":
      return route.source
        ? [home, page("visibility", () => simple.visibility(route.source!, locale), route.source)]
        : [home, page("tables", () => simple.tables())];
    case "settings":
      return [page("settings", () => simple.settings())];
    case "reports":
      return [page("reports", () => simple.reports())];
    case "report":
      return [page("report", () => simple.report(route.id, locale), route.id)];
    case "exports":
      return [page("exports", () => simple.exports())];
    case "export":
      return [page("export", () => simple.exportPage(route.name), route.name)];
    case "rules":
      return [page("rules", () => simple.rules(locale))];
    case "cash":
      return [page("cash", () => simple.cash(locale))];
    case "mail":
      return [page("mail", () => simple.mailAccount())];
    case "judge": {
      const { model } = route;
      return [[LISTS, () => judgements.lists()], ...(model ? [[rowsKey(model), () => judgements.rows(model)] as Read] : [])];
    }
    case "figure":
      return [page("numbers", () => simple.numbers(locale))];
    default:
      return [];
  }
}

/** Read what the page at `url` needs. Null when there is nothing to wait for. */
export function readPage(url: string, locale: Locale): Promise<unknown> | null {
  const query = url.indexOf("?");
  const route = query < 0 ? matchRoute(url) : matchRoute(url.slice(0, query), url.slice(query));
  const waits = readsOf(route, locale).flatMap(([key, load]) => readEarly(key, load) ?? []);
  return waits.length ? Promise.allSettled(waits) : null;
}

export function readFirstPage(pathname: string) {
  // Without a token every one of these would be refused.
  if (!api.getToken()) return;
  simpleConfig().then(
    (config) => {
      if (config.enabled) readPage(pathname, chosenLanguage() ?? config.locale);
    },
    () => {},
  );
}
