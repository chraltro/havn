/*
 * What the first page will ask for, asked for while its code is still on the
 * way, so that the numbers and the page arrive together. Imported by the
 * page's entry point, so it stays small.
 */
import { api } from "../api";
import { simple } from "./api";
import { chosenPeriod, dashboardKey, dashboards, lastFront, listKey } from "./dashboards";
import { simpleConfig } from "./entry";
import { chosenLanguage } from "./language";
import { answerKey, homeKey, readEarly } from "./seen";

export function readFirstPage(pathname: string) {
  // Without a token every one of these would be refused.
  if (!api.getToken()) return;
  const page = pathname.replace(/\/$/, "");
  const dashboard = /^\/simple\/d\/([^/]+)(\/present)?$/.exec(page);
  const answer = /^\/simple\/a\/([^/]+)$/.exec(page);
  if (page !== "/simple" && !dashboard && !answer) return;
  simpleConfig().then(
    (config) => {
      if (!config.enabled) return;
      const locale = chosenLanguage() ?? config.locale;
      const board = (id: string) => readEarly(dashboardKey(id, chosenPeriod(id), locale), () => dashboards.get(id, chosenPeriod(id), locale));
      if (dashboard) return board(decodeURIComponent(dashboard[1]));
      if (answer) {
        const slug = decodeURIComponent(answer[1]);
        return readEarly(answerKey(slug, locale), () => simple.getAnswer(slug, locale));
      }
      readEarly(homeKey(locale), () => simple.home(locale));
      readEarly(listKey(locale), () => dashboards.list(locale));
      const front = lastFront();
      if (front) board(front);
    },
    () => {},
  );
}
