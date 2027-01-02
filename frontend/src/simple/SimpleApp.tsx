import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useAuth } from "../AuthContext";
import SessionGate from "../SessionGate";
import { BarContext, EngineerContext, LocaleContext, useCopy } from "./context";
import { chosenLanguage, LANGUAGES, useLanguage } from "./language";
import { lockedToSimple, rememberView, simpleConfig, type SimpleConfig } from "./entry";
import Heading from "./parts/Heading";
import Link from "./parts/Link";
import MeMenu from "./parts/MeMenu";
import Notice from "./parts/Notice";
import WentBack from "./parts/WentBack";
import { simple } from "./api";
import Answer from "./pages/Answer";
import Answers from "./pages/Answers";
import Notes from "./pages/Notes";
import Cash from "./pages/Cash";
import Matching from "./pages/Matching";
import Rules from "./pages/Rules";
import DataUsePage from "./pages/DataUsePage";
import Dashboard from "./pages/Dashboard";
import Dashboards from "./pages/Dashboards";
import Export from "./pages/Export";
import Exports from "./pages/Exports";
import Figure from "./pages/Figure";
import Home from "./pages/Home";
import Judge from "./pages/Judge";
import Mail from "./pages/Mail";
import Present from "./pages/Present";
import Report from "./pages/Report";
import Reports from "./pages/Reports";
import ReportSetup from "./pages/ReportSetup";
import Settings from "./pages/Settings";
import Sources from "./pages/Sources";
import { useLoad } from "./pages/useLoad";
import Wizard from "./pages/Wizard";
import { followDevice } from "./look";
import { when } from "./format";
import { useOldNumbers } from "./offline";
import { problem } from "./problems";
import { useAway } from "./useAway";
import { useCopiedNumbers } from "./copiedNumbers";
import { useCellSum } from "../table/cellSum";
import { matchRoute, readBefore, useRoute } from "./route";
import CompanyBrand from "../looks/CompanyBrand";
import { useTextSizes } from "./textSize";
import { pullToLoad } from "./pullToLoad";
import { keepTopInPlace } from "./topInPlace";
import { keepScreenFit } from "../fitScreen";
import { keepWritingInView } from "../whileWriting";
import { readPage } from "./early";
import { pageKey, seen } from "./seen";
import "./simple.css";
import Waiting from "../Waiting";
import { endViewAs, viewAs } from "../viewAs";
import { brought } from "./brought";
import { OfferedContext, useBoardsChosen } from "./boards/choice";
import { useBoards } from "./boards/context";
import Frame from "./boards/Frame";
import Pager from "./boards/Pager";
import "./boards/boards.css";

function Page() {
  const { t } = useCopy();
  const route = useRoute();
  const bar = useContext(BarContext);
  const boards = useBoards();
  if (boards && (route.page === "home" || route.page === "dashboard")) return <Pager open={route.page === "dashboard" ? route.id : null} bar={bar} />;
  switch (route.page) {
    case "home":
      return <Home />;
    case "wizard":
      return <Wizard id={route.id} />;
    case "answers":
      return <Answers />;
    case "answer":
      return <Answer key={route.slug} slug={route.slug} />;
    case "figure":
      return <Figure key={route.to} to={route.to} />;
    case "dashboards":
      return <Dashboards />;
    case "dashboard":
      return <Dashboard key={route.id} id={route.id} />;
    case "present":
      return <Present key={route.id} id={route.id} />;
    case "sources":
      return <Sources source={route.source} />;
    case "settings":
      return <Settings />;
    case "reports":
      return <Reports />;
    case "report":
      return <Report key={`${route.id} ${route.version ?? ""}`} id={route.id} version={route.version} />;
    case "exports":
      return <Exports />;
    case "export":
      return <Export key={route.name} name={route.name} />;
    case "rules":
      return <Rules />;
    case "notes":
      return <Notes note={route.note} />;
    case "judge":
      return <Judge model={route.model} />;
    case "cash":
      return <Cash />;
    case "matching":
      return <Matching left={route.left} right={route.right} month={route.month} />;
    case "mail":
      return <Mail />;
    case "data_use":
      return <DataUsePage />;
    case "report_setup":
      return <ReportSetup key={`${route.id} ${route.board ?? ""}`} id={route.id} board={route.board} period={route.period} />;
    default: {
      const Brought = brought().pages?.[route.page];
      if (!Brought) return <Notice title={t("state.missing_title")}>{t("state.missing_text")}</Notice>;
      return <Brought key={JSON.stringify(route)} {...route} />;
    }
  }
}

/** Enter presses the screen's primary action while nothing else has the keyboard. */
function useEnterKey() {
  useEffect(() => {
    // Somebody who types while nothing has the keyboard believes it goes somewhere: their Enter is for that.
    let typing = false;
    const moved = () => {
      typing = false;
    };
    const press = (e: KeyboardEvent) => {
      if (e.repeat || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const at = e.target as HTMLElement;
      if (at !== document.body && at.tagName !== "H1") return;
      if (e.key.length === 1 && e.key !== " ") typing = true;
      if (e.key !== "Enter" || typing) return;
      document.querySelector<HTMLElement>(".sv-bar [data-sv-primary], .sv-first [data-sv-primary]")?.click();
    };
    document.addEventListener("keydown", press);
    document.addEventListener("focusin", moved);
    return () => {
      document.removeEventListener("keydown", press);
      document.removeEventListener("focusin", moved);
    };
  }, []);
}

/**
 * Whether this account may open the engineer view. False until the server has
 * said so: a link that appears a moment late is better than one that answers 403.
 */
function useMayEngineer(): boolean {
  const { authEnabled, currentUser } = useAuth();
  const [open, setOpen] = useState(!authEnabled);
  // Whoever was signed in already when the page opened has been asked about once.
  const known = currentUser?.attributes ? currentUser : null;
  useEffect(() => {
    if (!authEnabled) return;
    let stopped = false;
    (known ? Promise.resolve(known) : api.getMe()).then(
      (me) => {
        if (stopped) return;
        const locked = lockedToSimple(me);
        setOpen(!locked);
        // "/" must not send them to a view where every request is refused.
        if (locked && !viewAs()) rememberView("simple");
      },
      () => {},
    );
    return () => {
      stopped = true;
    };
  }, [authEnabled, known]);
  return open;
}

/** The kinds of page there is at least one of. What is not made yet is made from the foot of the front page. */
function TopLinks() {
  const { locale, t } = useCopy();
  const { page } = useRoute();
  const { data, failure } = useLoad(() => simple.menu(), [page, locale], () => pageKey("menu", locale));
  if (!data && !failure) return null;
  const has = data ?? { answers: true, dashboards: true, reports: true };
  if (!has.answers && !has.dashboards && !has.reports) return null;
  return (
    <nav className="sv-top-links" aria-label={t("nav.menu")}>
      {has.answers && <Link href="/simple/answers">{t("home.title")}</Link>}
      {has.dashboards && <Link href="/simple/d">{t("nav.dashboards")}</Link>}
      {has.reports && <Link href="/simple/reports">{t("nav.reports")}</Link>}
    </nav>
  );
}

const AS_ROLE: Record<string, "as.viewer" | "as.editor"> = { "role:viewer": "as.viewer", "role:editor": "as.editor" };

function Shell({ off }: { off: boolean }) {
  const { locale, t } = useCopy();
  const [bar, setBar] = useState<HTMLElement | null>(null);
  useEffect(() => (off ? undefined : readBefore((url) => readPage(url, locale))), [off, locale]);
  const engineer = useMayEngineer();
  useEnterKey();
  useCopiedNumbers();
  useCellSum();
  const away = useAway<HTMLDivElement>();
  const old = useOldNumbers();
  const boards = useBoardsChosen() && !off;
  const under = (
    <>
      {old && (
        <p className="sv-old" role="status">
          {t("state.old", { when: when(locale, new Date(old).toISOString()) })}
        </p>
      )}
      <main>
        {off ? (
          <div className="sv-page">
            <Heading name={t("state.off_title")} />
            <p className="sv-lead">{t("state.off_text")}</p>
          </div>
        ) : (
          bar && (
            <BarContext.Provider value={bar}>
              <Page />
            </BarContext.Provider>
          )
        )}
      </main>
      <div className="sv-bar" ref={setBar} />
    </>
  );
  return (
    <EngineerContext.Provider value={engineer}>
    <div className={boards ? "sv hb" : "sv"} ref={away}>
      {viewAs() && (
        <div className="sv-as" role="status">
          <span>{t(AS_ROLE[viewAs()!] ?? "as.person", { name: viewAs()!.replace(/^user:/, "") })}</span>
          <button type="button" className="sv-textlink" onClick={endViewAs}>{t("as.end")}</button>
        </div>
      )}
      {!off && <WentBack />}
      {boards ? (
        <Frame>{under}</Frame>
      ) : (
        <>
          <header className="sv-top">
            <Link href="/simple" aria-label={`havn, ${t("nav.home").toLowerCase()}`}>
              havn
            </Link>
            {!off && <TopLinks />}
            {!off && <MeMenu />}
            {off && engineer && (
              <Link href="/" className="sv-top-right">
                {t("nav.engineer")}
              </Link>
            )}
          </header>
          {under}
        </>
      )}
    </div>
    </EngineerContext.Provider>
  );
}

export default function SimpleApp() {
  const auth = useAuth();
  const [config, setConfig] = useState<SimpleConfig | null>(null);
  const [failed, setFailed] = useState<unknown>(null);
  const locale = useLanguage(config?.locale);
  const load = useCallback(() => {
    setFailed(null);
    simpleConfig().then(setConfig, (e) => setFailed(e ?? new Error()));
  }, []);
  useEffect(load, [load]);
  // What one person read is not shown to the next one to sign in here.
  // Nothing is forgotten when the page opens: what was asked for early is this person's own.
  const signedOut = auth.authRequired;
  const was = useRef(signedOut);
  useEffect(() => {
    if (was.current !== signedOut) seen.forget();
    was.current = signedOut;
  }, [signedOut]);
  useEffect(() => {
    const root = document.documentElement;
    const before = root.lang;
    root.classList.add("sv-root");
    if (locale) root.lang = locale;
    return () => {
      root.lang = before;
      root.classList.remove("sv-root");
    };
  }, [locale]);

  useTextSizes();
  useEffect(followDevice, []);
  useEffect(keepTopInPlace, []);
  useEffect(() => pullToLoad(), []);
  useEffect(keepWritingInView, []);
  useEffect(keepScreenFit, []);

  const NewPassword = brought().pages?.["new-password"];
  const chosen = chosenLanguage();
  const down = failed ?? (auth.unreachable && !auth.authChecked ? new Error("Network error") : null);
  if (down)
    return (
      <div className="sv">
        <Notice title="havn" retry={failed ? load : auth.retry}>
          {/* Which language to use is part of what could not be read, unless it was chosen here. */}
          {(chosen ? [chosen] : LANGUAGES.map((l) => l.id)).map((l) => problem(l, down)).join(" ")}
        </Notice>
      </div>
    );
  if (!config || !locale || !auth.authChecked)
    return (
      <div className="sv">
        <main>
          <div className="sv-page">
            <Waiting label="havn" lines={4} />
          </div>
        </main>
      </div>
    );
  // Whoever opens it has forgotten the password, and another person may be signed in here.
  if (config.enabled && NewPassword && matchRoute(window.location.pathname).page === "new-password")
    return (
      <LocaleContext.Provider value={locale}>
        <div className="sv">
          <main>
            <NewPassword />
          </main>
        </div>
      </LocaleContext.Provider>
    );
  const shell = (
    <LocaleContext.Provider value={locale}>
      <OfferedContext.Provider value>
        <Shell off={!config.enabled} />
      </OfferedContext.Provider>
    </LocaleContext.Provider>
  );
  return config.enabled ? (
    <SessionGate>
      <CompanyBrand>{shell}</CompanyBrand>
    </SessionGate>
  ) : (
    shell
  );
}
