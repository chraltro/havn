import { Children, type ReactNode } from "react";
import { brought } from "../brought";
import { useCopy, useEngineerLink } from "../context";
import { chooseLook, useHighContrast, useLook } from "../look";
import Disclosure from "../parts/Disclosure";
import Link from "../parts/Link";
import { useMe } from "../parts/MeMenu";
import type { StringId } from "../strings";
import type { Home } from "../types";
import { chooseBoards } from "./choice";
import type { Boards } from "./context";
import Sheet from "./Sheet";

/** So many of what is behind "more" are named on its line, so that somebody who looks for one of them opens it. */
const HINTED = 3;

const Group = ({ className, children }: { className: string; children: ReactNode }) => {
  const shown = Children.toArray(children);
  return shown.length ? (
    <ul className={className}>
      {shown.map((link, i) => (
        <li key={i}>{link}</li>
      ))}
    </ul>
  ) : null;
};

/** Everywhere there is to go: the dashboards first, then the pages that are used often, and the rest behind one line. */
export default function Menu({ boards, home, at, onClose }: { boards: Pick<Boards, "tabs" | "asking" | "build">; home: Home | null; at: string | null; onClose: () => void }) {
  const { t } = useCopy();
  const engineer = useEngineerLink();
  const dark = useLook() === "dark";
  const contrast = useHighContrast();
  const { me, name, may, signOut } = useMe();
  const { start, starting, canAsk, empty } = boards.asking;
  const to = (href: string, label: StringId) => <Link href={href}>{t(label)}</Link>;
  const data = !!home?.sources.length;
  const begin = (label: StringId, run: () => unknown) => (
    <button type="button" disabled={starting} onClick={run}>
      {t(label)}
    </button>
  );
  const waits = home?.judge?.reduce((sum, j) => sum + j.open, 0) ?? 0;
  const more = (
    [
      (home?.can_connect || home?.can_upload) && ["boards.connect", () => start("new_source")],
      data && ["boards.cash", "/simple/cash"],
      data && ["boards.matching", "/simple/matching"],
      data && ["exports.title", "/simple/exports"],
      canAsk && boards.build && ["dash.make", () => start("new_dashboard", { at_once: true })],
      canAsk && ["boards.figure", "/simple/figure"],
      !!brought().pages?.connect && [home?.bi ? "connect.link" : "connect.link_excel", "/simple/connect"],
    ] as (false | undefined | [StringId, string | (() => unknown)])[]
  ).filter((x) => !!x);
  return (
    <Sheet kind="menu" title={t("nav.menu")} onClose={onClose}>
      <nav aria-label={t("nav.menu")}>
        {!empty && (
          <Group className="hb-menu-boards">
            {boards.tabs.map((tab) => (
              <Link key={tab.key} href={tab.path} aria-current={tab.key === at ? "page" : undefined}>
                {tab.name}
              </Link>
            ))}
            <Link className="hb-menu-all" href="/simple/d">
              {t("boards.all")}
            </Link>
          </Group>
        )}
        <Group className="hb-menu-pages">
          {waits > 0 && (
            <Link href={home!.judge!.length === 1 ? `/simple/judge/${encodeURIComponent(home!.judge![0].model)}` : "/simple/judge"}>
              {t("judge.title")}
              <span className="hb-menu-count">{waits}</span>
            </Link>
          )}
          {!empty && to("/simple/answers", "home.title")}
          {!empty && to("/simple/reports", "nav.reports")}
          {to("/simple/notes", "boards.notes")}
          {data && to("/simple/sources", "boards.sources")}
          {to("/simple/rules", "boards.rules")}
          {to("/simple/settings", "settings.title")}
        </Group>
        {more.length > 0 && (
          <div className="hb-menu-more">
            <Disclosure
              label={
                <>
                  {t("foot.more")}
                  <small>{more.slice(0, HINTED).map(([label]) => t(label)).join(", ")}</small>
                </>
              }
              openLabel={t("foot.more")}
            >
              <Group className="">{more.map(([label, way]) => (typeof way === "string" ? to(way, label) : begin(label, way)))}</Group>
            </Disclosure>
          </div>
        )}
        <Group className="hb-menu-last">
          {!contrast && begin(dark ? "look.to_light" : "look.to_dark", () => chooseLook(dark ? "light" : "dark"))}
          {begin("boards.older", () => (onClose(), chooseBoards(false)))}
          {engineer && to("/", "nav.engineer")}
          {me && begin("nav.sign_out", signOut)}
        </Group>
        {me && (
          <p className="hb-menu-me">
            {name}
            {may && `. ${t(`settings.can_${may}`)}`}
          </p>
        )}
      </nav>
    </Sheet>
  );
}
