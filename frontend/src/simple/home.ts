import { simple } from "./api";
import { homeKey, seen } from "./seen";
import type { Home, Locale } from "./types";

/**
 * The front page. The first time it may come before its answers' numbers do, marked `pending`.
 * With the numbers of last time on the screen, the new ones are waited for instead.
 */
export async function readHome(locale: Locale): Promise<Home> {
  const got = await simple.homeQuick(locale);
  const before = seen.get<Home>(homeKey(locale));
  return got.pending && before && !before.pending ? simple.home(locale) : got;
}
