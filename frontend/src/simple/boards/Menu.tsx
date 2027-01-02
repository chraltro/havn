import { Children, type ReactNode } from "react";
import { brought } from "../brought";
import { useCopy, useEngineerLink } from "../context";
import { chooseLook, useHighContrast, useLook } from "../look";
import Link from "../parts/Link";
import { useMe } from "../parts/MeMenu";
import type { StringId } from "../strings";
import type { Home } from "../types";
import { chooseBoards } from "./choice";
import type { Boards } from "./context";
import Sheet from "./Sheet";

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

/** Everywhere there is to go: the dashboards first, then the pages that are used often, and the rest small under them. */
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
              {t(boards.build ? "boards.all" : "boards.all_reader")}
            </Link>
          </Group>
        )}
        <Group className="hb-menu-pages">
          {!empty && to("/simple/answers", "home.title")}
          {!empty && to("/simple/reports", "nav.reports")}
          {to("/simple/notes", "boards.notes")}
          {to("/simple/rules", "boards.rules")}
          {data && to("/simple/sources", "boards.sources")}
          {to("/simple/settings", "settings.title")}
        </Group>
        <Group className="hb-menu-more">
          {(home?.can_connect || home?.can_upload) && begin("boards.connect", () => start("new_source"))}
          {canAsk && boards.build && begin("dash.make", () => start("new_dashboard", { at_once: true }))}
          {canAsk && to("/simple/figure", "boards.figure")}
          {data && to("/simple/matching", "boards.matching")}
          {data && to("/simple/cash", "boards.cash")}
          {data && to("/simple/exports", "exports.title")}
          {!!brought().pages?.connect && to("/simple/connect", home?.bi ? "connect.link" : "connect.link_excel")}
        </Group>
        <Group className="hb-menu-more hb-menu-last">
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
