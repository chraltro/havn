import { useState, useEffect, useRef } from "react";
import { api } from "../api";
import { pathToTab } from "../navigation";
import { simpleConfig } from "../simple/entry";

/**
 * Whether the tour may open without being asked for: only in a workspace with
 * nothing in it yet. Someone who comes from the simple view, or to models that
 * are already there, has not come to be shown around. Settings can open it at
 * any time. No answer from the server counts as no.
 */
async function tourOpensItself() {
  const [config, models] = await Promise.all([simpleConfig(), api.listModels()]);
  return !config?.enabled && models.length === 0;
}

/** The first-visit tour and the sample project it runs on. */
export function useOnboarding({ addOutput, showConfirm, setActiveTab }) {
  // Onboarding state — per-project, keyed by project name
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const [isSampleProject, setIsSampleProject] = useState(false);
  const onboardingProjectRef = useRef(null);
  // The page a first-time visitor actually asked for. The tour walks them
  // through other tabs, and a deep link (a colleague's /data/dashboards) used
  // to end on wherever the tour stopped instead.
  const tourReturnTabRef = useRef(null);
  useEffect(() => {
    api.getOverview().then(async (overview) => {
      const name = overview.project_name || "__default__";
      onboardingProjectRef.current = name;
      setIsSampleProject(!!overview.is_sample);
      if (!localStorage.getItem(`havn_onboarding_completed:${name}`) && await tourOpensItself()) {
        tourReturnTabRef.current = pathToTab(window.location.pathname);
        setOnboardingOpen(true);
      }
    }).catch(() => {});
  }, []);

  function handleOnboardingComplete() {
    setOnboardingOpen(false);
    const name = onboardingProjectRef.current || "__default__";
    localStorage.setItem(`havn_onboarding_completed:${name}`, "true");
    const back = tourReturnTabRef.current;
    tourReturnTabRef.current = null;
    if (back && back !== "Overview") setActiveTab(back);
  }

  async function handleClearSample() {
    try {
      await api.clearSampleProject();
      window.location.reload();
    } catch (e) {
      addOutput("error", `Failed to clear sample project: ${e.message || e}`);
    }
  }

  // Home's "Start fresh" and the tour's last step deleted every project file
  // and the warehouse on a single click. The Overview banner asks on its own
  // and calls handleClearSample directly.
  async function confirmClearSample() {
    const ok = await showConfirm(
      "Start fresh?",
      "This deletes the warehouse, its restore points and everything in ingest/, transform/, export/, macros/, seeds/, contracts/ and notebooks/, including files you added yourself. project.yml is reset to an empty project; .env and .gitignore are kept.",
      "Delete and start fresh",
      true,
    );
    if (ok) await handleClearSample();
  }

  function showGuide() {
    setOnboardingOpen(true);
  }

  return {
    onboardingOpen, isSampleProject, handleOnboardingComplete, handleClearSample,
    confirmClearSample, showGuide,
  };
}
