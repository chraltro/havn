import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useCopy } from "../context";
import { dashboards, lastFront, listKey, rememberFront, type DashboardList } from "../dashboards";
import { readHome } from "../home";
import { reducedMotion } from "../motion";
import { useAsking } from "../pages/useAsking";
import { useLoad } from "../pages/useLoad";
import Link from "../parts/Link";
import Logo from "../parts/Logo";
import { navigate, readAhead, useRoute } from "../route";
import { homeKey, seen } from "../seen";
import type { Home } from "../types";
import Ask from "./Ask";
import { askedLast, rememberAsks } from "./choice";
import { BoardsContext, FRONT, type About, type Boards, type Tab } from "./context";
import Menu from "./Menu";

const pathOf = (id: string) => `/simple/d/${encodeURIComponent(id)}`;

/** The dashboards there are, the one on the front page first. Where nobody has put anything there, the first of them is. */
function useTabs(home: Home | null, open: string | null) {
  const { locale, t } = useCopy();
  const { page } = useRoute();
  const list = useLoad<DashboardList>(() => dashboards.list(locale), [locale, page], () => listKey(locale));
  const { data } = list;
  const answers = home?.answers.some((a) => a.front);
  // Until it is known, the one that was there last time is on its way already.
  const guess = lastFront();
  const known = !data || data.dashboards.some((d) => d.id === guess) ? guess : null;
  const front = data?.front ?? (list.failure && !data ? null : data && home ? (answers ? null : (data.dashboards[0]?.id ?? null)) : (known ?? undefined));
  useEffect(() => {
    if (data && home && front !== undefined) rememberFront(front);
  }, [data, home, front]);
  const tabs = useMemo(() => {
    const first = data?.dashboards.find((d) => d.id === front);
    const others = (data?.dashboards ?? []).filter((d) => d.id !== front).map((d): Tab => ({ key: d.id, name: d.title, path: pathOf(d.id) }));
    // One that was made just now, before the list has it.
    if (open && open !== front && !others.some((x) => x.key === open)) others.push({ key: open, name: t("dash.another"), path: pathOf(open) });
    return [{ key: FRONT, name: first?.title ?? t("boards.front"), path: "/simple" }, ...others];
  }, [data, front, open, t]);
  return { tabs, front, build: !!data?.can?.build, renamed: list.reload, /** Whether these are all there are. */ sure: !!data || !!list.failure };
}

/** The air on each side of a name, which the line under it leaves out. */
const ASIDE = 12;

/** The names of the boards, with a line under the one that is shown. The line follows the finger from one to the next. */
function Names({ boards, at }: { boards: Boards; at: string | null }) {
  const { t } = useCopy();
  const box = useRef<HTMLElement>(null);
  const { tabs, follow, go, still } = boards;
  const now = tabs.findIndex((x) => x.key === at);
  useLayoutEffect(() => {
    const el = box.current!;
    const line = el.querySelector<HTMLElement>(".hb-line")!;
    const names = [...el.querySelectorAll<HTMLElement>("a")];
    let shown = -1;
    const put = (place: number) => {
      const [a, b] = [names[Math.floor(place)], names[Math.min(names.length - 1, Math.ceil(place))]];
      if (!a) return;
      const part = place % 1;
      const [left, width] = [a.offsetLeft + (b.offsetLeft - a.offsetLeft) * part, a.offsetWidth + (b.offsetWidth - a.offsetWidth) * part];
      line.style.transform = `translateX(${left + ASIDE}px) scaleX(${(width - 2 * ASIDE) / 100})`;
      const nearest = Math.round(place);
      if (nearest === shown) return;
      const first = shown < 0;
      shown = nearest;
      const on = names[nearest];
      el.scrollTo?.({ left: on.offsetLeft - (el.clientWidth - on.offsetWidth) / 2, behavior: first || reducedMotion() ? "auto" : "smooth" });
    };
    const again = () => void (now >= 0 && ((shown = -1), put(now)));
    follow.current = (place) => put(Math.max(0, Math.min(names.length - 1, place)));
    again();
    // Letters of another width than those it was measured with.
    let here = true;
    document.fonts?.ready.then(() => here && again());
    window.addEventListener("resize", again);
    return () => {
      here = false;
      window.removeEventListener("resize", again);
      follow.current = null;
    };
  }, [tabs, now, follow]);
  const press = (e: MouseEvent, tab: Tab) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (still) return;
    if (go.current) go.current(tab.key);
    else navigate(tab.path, { top: true });
  };
  return (
    <nav ref={box} className="hb-names-of" aria-label={t("boards.label")} data-still={still ? "" : undefined}>
      {tabs.map((tab) => (
        <a key={tab.key} href={tab.path} aria-current={tab.key === at ? "page" : undefined} onPointerDown={() => void readAhead(tab.path)} onClick={(e) => press(e, tab)}>
          {tab.name}
        </a>
      ))}
      <i className="hb-line" hidden={now < 0} />
    </nav>
  );
}

/** The top of the window with the boards' names, and at its foot, or at the right of the top on a wide screen, the question and the menu. */
export default function Frame({ children }: { children: ReactNode }) {
  const { locale, t } = useCopy();
  const route = useRoute();
  const open = route.page === "dashboard" ? route.id : null;
  const onBoards = route.page === "home" || !!open;
  const [told, tell] = useState<Home | null>(null);
  const home = told ?? seen.get<Home>(homeKey(locale)) ?? null;
  const asking = useAsking(home);
  const { tabs, front, build, renamed, sure } = useTabs(home, open);
  const [period, setPeriod] = useState<HTMLElement | null>(null);
  const [still, setStill] = useState(false);
  const [about, setAbout] = useState<About | null>(null);
  const [over, setOver] = useState<"ask" | "menu" | null>(null);
  const follow = useRef<((place: number) => void) | null>(null);
  const go = useRef<((key: string) => void) | null>(null);
  const reread = useCallback(() => void readHome(locale).then(tell, () => {}), [locale]);
  // On another page than the front page nothing else reads what there is to ask and to go to.
  useEffect(() => {
    if (over || (!home && !onBoards)) reread();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [over, onBoards, reread]);
  const here = JSON.stringify(route);
  useEffect(() => setOver(null), [here]);
  useEffect(() => {
    if (new URLSearchParams(window.location.search).has("ask")) setOver("ask");
  }, [here]);
  const boards = useMemo<Boards>(
    () => ({ tabs, front, build, asking, tell, renamed, period, follow, go, still, setStill, setAbout }),
    [tabs, front, build, asking, renamed, period, still],
  );
  const at = route.page === "home" || (open && open === front) ? FRONT : open;
  // The phone brings up its keyboard only for a field that gets the cursor in the press itself.
  const ask = (show: () => void) => {
    flushSync(show);
    document.querySelector<HTMLElement>(".hb-over-ask textarea")?.focus();
  };
  const asks = home ? asking.canAsk : askedLast();
  useEffect(() => void (home && rememberAsks(asking.canAsk)), [home, asking.canAsk]);
  const askAll = { label: t("boards.ask"), ask: () => setOver("ask") };
  const buttons = (of: About) => (
    <>
      {asks && (
        <button type="button" className="hb-ask" onClick={() => ask(of.ask)}>
          {of.label}
        </button>
      )}
      <button type="button" className="hb-menu" aria-haspopup="dialog" aria-expanded={over === "menu"} onClick={() => setOver("menu")}>
        {t("nav.menu")}
      </button>
    </>
  );
  return (
    <BoardsContext.Provider value={boards}>
      <header className="sv-top hb-top" data-bare={asking.empty ? "" : undefined} data-one={tabs.length < 2 ? (sure ? "sure" : "") : undefined}>
        <Link className="hb-havn" href="/simple" aria-label={`havn, ${t("nav.home").toLowerCase()}`}>
          havn
        </Link>
        <Logo />
        {asking.empty ? <span className="hb-names-of" /> : <Names boards={boards} at={at} />}
        {onBoards && <span ref={setPeriod} className="hb-period-of" />}
        <span className="hb-top-do">{buttons(askAll)}</span>
      </header>
      {children}
      <div className="hb-foot">{buttons(about ?? askAll)}</div>
      {over === "ask" && <Ask asking={asking} home={home} reread={reread} onClose={() => setOver(null)} />}
      {over === "menu" && <Menu boards={boards} home={home} at={at} onClose={() => setOver(null)} />}
    </BoardsContext.Provider>
  );
}
