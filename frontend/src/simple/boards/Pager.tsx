import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import Waiting from "../../Waiting";
import { BarContext, useCopy } from "../context";
import { reducedMotion } from "../motion";
import Dashboard from "../pages/Dashboard";
import Home from "../pages/Home";
import { navigate } from "../route";
import { FRONT, PanelContext, useBoards, type Tab } from "./context";

/** How long it has been at rest before the board is the one that is shown. */
const REST_MS = 90;
/** The boards beside the one that is shown are made once that has its numbers, and at the latest after so many looks. */
const BESIDE_MS = 1200;
const LOOKS = 8;

function Panel({ tab, on, made, bar }: { tab: Tab; on: boolean; made: boolean; bar: HTMLElement | null }) {
  const { t } = useCopy();
  // What a board beside the one that is shown has to say in the bar, it says nowhere.
  const aside = useMemo(() => document.createElement("div"), []);
  const panel = useMemo(() => ({ on }), [on]);
  return (
    <section className="hb-panel" data-board={tab.key} data-on={on ? "" : undefined} aria-label={tab.name} inert={!on}>
      <PanelContext.Provider value={panel}>
        <BarContext.Provider value={on ? bar : aside}>
          {made ? (
            tab.key === FRONT ? (
              <Home />
            ) : (
              <Dashboard id={tab.key} />
            )
          ) : (
            <div className="sv-page hb-wait">
              <Waiting label={t("state.loading")} lines={6} />
            </div>
          )}
        </BarContext.Provider>
      </PanelContext.Provider>
    </section>
  );
}

/**
 * The boards, side by side. They are moved sideways by the browser's own scrolling; up and down it is the page that
 * scrolls, as on every other page, and each board is found again as far down as it was left.
 */
export default function Pager({ open, bar }: { open: string | null; bar: HTMLElement | null }) {
  const { tabs, front, follow, go, still } = useBoards()!;
  const box = useRef<HTMLDivElement>(null);
  const wanted = open && open !== front ? open : FRONT;
  const [at, setAt] = useState(wanted);
  const [made, setMade] = useState<string[]>([wanted]);
  const down = useRef(new Map<string, number>());
  const keys = tabs.map((x) => x.key);
  const now = Math.max(0, keys.indexOf(at));
  const latest = useRef({ keys, at, tabs, still });
  latest.current = { keys, at, tabs, still };
  const make = useCallback((more: (string | undefined)[]) => setMade((was) => (more.every((k) => !k || was.includes(k)) ? was : [...new Set([...was, ...more.filter((k) => k !== undefined)])])), []);

  /** The others stand as high as they would if the page were scrolled as it was when they were left. */
  const align = useCallback(() => {
    for (const el of box.current?.children ?? []) {
      const { board } = (el as HTMLElement).dataset;
      const by = board === latest.current.at ? 0 : window.scrollY - (down.current.get(board!) ?? 0);
      (el as HTMLElement).style.transform = by ? `translateY(${by}px)` : "";
    }
  }, []);

  const show = useCallback(
    (key: string) => {
      const { at, tabs } = latest.current;
      if (key === at) return;
      down.current.set(at, window.scrollY);
      navigate(tabs.find((x) => x.key === key)?.path ?? "/simple", { replace: true });
      make([key]);
      setAt(key);
    },
    [make],
  );

  // The address bar names another: a link, or Back.
  useEffect(() => {
    if (wanted === latest.current.at) return;
    down.current.set(latest.current.at, window.scrollY);
    make([wanted]);
    setAt(wanted);
  }, [wanted, make]);

  useLayoutEffect(() => {
    const el = box.current!;
    for (const panel of el.children) (panel as HTMLElement).style.transform = "";
    const left = still ? 0 : now * el.clientWidth;
    if (Math.abs(el.scrollLeft - left) > 1) el.scrollLeft = left;
    follow.current?.(now);
    // While one is changed the others are out of the way, and then they are back.
  }, [now, at, still, follow]);
  // What a board has to offer is pressed at its foot, and the page that opens begins at its top. Going back finds the board where it was.
  useLayoutEffect(() => () => window.scrollTo?.(0, 0), []);
  const first = useRef(true);
  useLayoutEffect(() => {
    if (first.current) first.current = false;
    else window.scrollTo?.(0, down.current.get(at) ?? 0);
  }, [at]);

  useEffect(() => {
    const beside = [keys[now - 1], keys[now + 1]];
    let looks = 0;
    const timer = setInterval(() => {
      if (++looks < LOOKS && !box.current?.querySelector("[data-on] .hb-fields")) return;
      clearInterval(timer);
      make(beside);
    }, BESIDE_MS);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [keys.join(), now, make]);

  useEffect(() => {
    const el = box.current!;
    let timer: ReturnType<typeof setTimeout>;
    let moving = false;
    const rest = () => {
      if (latest.current.still) return void (moving = false);
      const place = el.scrollLeft / (el.clientWidth || 1);
      const nearest = Math.round(place);
      // A finger is still on it, halfway.
      if (Math.abs(place - nearest) * el.clientWidth > 2) return void (timer = setTimeout(rest, REST_MS));
      moving = false;
      const key = latest.current.keys[nearest];
      if (key) show(key);
    };
    const moved = () => {
      if (latest.current.still) return;
      const place = el.scrollLeft / (el.clientWidth || 1);
      if (!moving) {
        moving = true;
        align();
        make([latest.current.keys[Math.floor(place)], latest.current.keys[Math.ceil(place)]]);
      }
      follow.current?.(place);
      clearTimeout(timer);
      timer = setTimeout(rest, REST_MS);
    };
    // A window of another width has the board at another place.
    const resized = () => void (latest.current.still || (el.scrollLeft = latest.current.keys.indexOf(latest.current.at) * el.clientWidth));
    el.addEventListener("scroll", moved, { passive: true });
    el.addEventListener("touchstart", align, { passive: true });
    window.addEventListener("resize", resized);
    return () => {
      clearTimeout(timer);
      el.removeEventListener("scroll", moved);
      el.removeEventListener("touchstart", align);
      window.removeEventListener("resize", resized);
    };
  }, [align, follow, make, show]);

  useEffect(() => {
    go.current = (key) => {
      const { keys, at } = latest.current;
      const [from, to] = [keys.indexOf(at), keys.indexOf(key)];
      const smooth = !reducedMotion();
      if (to === from) return window.scrollTo({ top: 0, behavior: smooth ? "smooth" : "auto" });
      if (!smooth || Math.abs(to - from) > 1 || !box.current!.scrollTo) return show(key);
      make([key]);
      align();
      box.current!.scrollTo({ left: to * box.current!.clientWidth, behavior: "smooth" });
    };
    return () => void (go.current = null);
  }, [align, go, make, show]);

  return (
    <div ref={box} className="hb-boards" data-still={still ? "" : undefined}>
      {tabs.map((tab) => (
        <Panel key={tab.key} tab={tab} on={tab.key === at} made={made.includes(tab.key)} bar={bar} />
      ))}
    </div>
  );
}
