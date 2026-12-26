import { useState, useEffect, useCallback, useRef } from "react";
import { tabToPath, pathToTab, pathToDashboard, canonicalPath } from "../navigation";
import { preloadTab } from "./pages";

/** The active tab, kept in step with the URL and the browser's history. */
export function useTabNavigation({ setHintTrigger }) {
  const tabSwitchCountRef = useRef(0);
  // Tab/UI state - initialize from URL
  const [activeTab, _setActiveTab] = useState(() => pathToTab(window.location.pathname));

  // Wrap setActiveTab to also push URL
  const setActiveTab = useCallback((tab) => {
    _setActiveTab(tab);
    const path = tabToPath(tab);
    const at = window.location.pathname;
    // An open dashboard has a path of its own under its tab, and keeps it.
    if (at !== path && !(pathToTab(at) === tab && pathToDashboard(at))) {
      history.pushState({ tab }, "", path);
    }
  }, []);
  // An old or partial URL (/develop, /explore/dag) is rewritten in place to
  // its canonical path, so bookmarks and shared links converge.
  useEffect(() => {
    const canonical = canonicalPath(window.location.pathname);
    if (window.location.pathname !== canonical) {
      history.replaceState({ tab: activeTab }, "", canonical + window.location.search + window.location.hash);
    }
    // Only on first load; navigation after that goes through setActiveTab.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Browser back/forward navigation
  useEffect(() => {
    function onPopState() {
      const tab = pathToTab(window.location.pathname);
      _setActiveTab(tab);
    }
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const pendingSubTabRef = useRef(null);

  function navigateToTab(tab) {
    // Support "Quality:Contracts:filterValue" format to navigate to a sub-tab with filter
    if (tab.includes(":")) {
      const parts = tab.split(":");
      const mainTab = parts[0];
      const subTab = parts[1];
      const filter = parts[2] || null;
      pendingSubTabRef.current = { tab: mainTab, subTab, filter };
      setActiveTab(mainTab);
      // Dispatch after React render so the target panel is mounted. The
      // panel's chunk may still be downloading, so wait for it first.
      preloadTab(mainTab).then(() => setTimeout(() => {
        window.dispatchEvent(new CustomEvent("havn-subtab", { detail: { tab: mainTab, subTab, filter } }));
        pendingSubTabRef.current = null;
      }, 100));
    } else {
      setActiveTab(tab);
    }
    tabSwitchCountRef.current += 1;
    setHintTrigger("tabSwitchCount", tabSwitchCountRef.current);
  }

  return { activeTab, setActiveTab, navigateToTab };
}
