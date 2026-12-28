import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useAuth } from "../AuthContext";
import SessionGate from "../SessionGate";
import { BarContext, EngineerContext, LocaleContext, useCopy } from "./context";
import { chosenLanguage, LANGUAGES, useLanguage } from "./language";
import { lockedToSimple, rememberView, simpleConfig, type SimpleConfig } from "./entry";
import Heading from "./parts/Heading";
import Link from "./parts/Link";
import Notice from "./parts/Notice";
import Answer from "./pages/Answer";
import Connect from "./pages/Connect";
import Dashboard from "./pages/Dashboard";
import Dashboards from "./pages/Dashboards";
import Export from "./pages/Export";
import Exports from "./pages/Exports";
import Figure from "./pages/Figure";
import Home from "./pages/Home";
import Present from "./pages/Present";
import Report from "./pages/Report";
import Reports from "./pages/Reports";
import ReportSetup from "./pages/ReportSetup";
import Settings from "./pages/Settings";
import Sources from "./pages/Sources";
import Wizard from "./pages/Wizard";
import { problem } from "./problems";
import { readBefore, useRoute } from "./route";
import { readPage } from "./early";
import { seen } from "./seen";
import "./simple.css";
import Waiting from "../Waiting";

function Page() {
  const { t } = useCopy();
  const route = useRoute();
  switch (route.page) {
    case "home":
      return <Home />;
    case "wizard":
      return <Wizard id={route.id} />;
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
      return <Report key={route.id} id={route.id} />;
    case "exports":
      return <Exports />;
    case "export":
      return <Export key={route.name} name={route.name} />;
    case "connect":
      return <Connect />;
    case "report_setup":
      return <ReportSetup key={route.id} id={route.id} />;
    default:
      return <Notice title={t("state.missing_title")}>{t("state.missing_text")}</Notice>;
  }
}

/** Enter presses the screen's primary action while nothing else has the keyboard. */
function useEnterKey() {
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || e.repeat || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const at = e.target as HTMLElement;
      if (at !== document.body && at.tagName !== "H1") return;
      document.querySelector<HTMLElement>(".sv-bar [data-sv-primary], .sv-first [data-sv-primary]")?.click();
    };
    document.addEventListener("keydown", press);
    return () => document.removeEventListener("keydown", press);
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
        if (locked) rememberView("simple");
      },
      () => {},
    );
    return () => {
      stopped = true;
    };
  }, [authEnabled, known]);
  return open;
}

function Shell({ off }: { off: boolean }) {
  const { locale, t } = useCopy();
  const [bar, setBar] = useState<HTMLElement | null>(null);
  useEffect(() => (off ? undefined : readBefore((url) => readPage(url, locale))), [off, locale]);
  const engineer = useMayEngineer();
  useEnterKey();
  return (
    <div className="sv">
      <header className="sv-top">
        <Link href="/simple" aria-label={`havn, ${t("nav.home").toLowerCase()}`}>
          havn
        </Link>
        {!off && (
          <Link href="/simple/d" className="sv-top-link">
            {t("nav.dashboards")}
          </Link>
        )}
        {off && engineer && (
          <Link href="/" className="sv-top-right">
            {t("nav.engineer")}
          </Link>
        )}
      </header>
      <main>
        {off ? (
          <div className="sv-page">
            <Heading name={t("state.off_title")} />
            <p className="sv-lead">{t("state.off_text")}</p>
          </div>
        ) : (
          bar && (
            <BarContext.Provider value={bar}>
              <EngineerContext.Provider value={engineer}>
                <Page />
              </EngineerContext.Provider>
            </BarContext.Provider>
          )
        )}
      </main>
      <div className="sv-bar" ref={setBar} />
    </div>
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
  const shell = (
    <LocaleContext.Provider value={locale}>
      <Shell off={!config.enabled} />
    </LocaleContext.Provider>
  );
  return config.enabled ? <SessionGate>{shell}</SessionGate> : shell;
}
