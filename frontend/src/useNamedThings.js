import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { dashboardPath } from "./navigation";
import { settingsFor } from "./settingsSections";
import { useCan, useSignInOn } from "./AuthContext";
import { together } from "./parts";

/** Goes to an address inside the engineer view without loading the page again. */
function go(path) {
  history.pushState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

const list = (ask) => Promise.resolve(ask?.()).then((r) => r || []).catch(() => []);

/**
 * What the search box finds besides files, tables and commands: everything a
 * person has given a name. Asked for each time the box opens; what cannot be
 * read, or may not be, is left out.
 */
export default function useNamedThings(isOpen, onNavigate) {
  const can = useCan();
  const signInOn = useSignInOn();
  const [found, setFound] = useState({});

  useEffect(() => {
    if (!isOpen) return undefined;
    let here = true;
    const keep = (kind) => (rows) => { if (here) setFound((f) => ({ ...f, [kind]: Array.isArray(rows) ? rows : [] })); };
    list(api.listDashboards).then(keep("dashboards"));
    list(api.listAnswers).then(keep("answers"));
    list(() => api.getQueryHistory().then((h) => h.saved)).then(keep("queries"));
    if (can("write")) list(api.listReports).then(keep("reports"));
    if (can("execute")) list(() => api.listJobs()).then(keep("jobs"));
    if (together.listUsers && can("manage_users")) list(together.listUsers).then(keep("users"));
    return () => { here = false; };
  }, [isOpen, can]);

  return useMemo(() => {
    const all = (kind, item) => (found[kind] || []).map(item);
    return [
      ...all("dashboards", (d) => ({ id: `dashboard:${d.id}`, name: d.name, secondary: d.description || "dashboard", category: "Dashboards", icon: "DB", open: () => go(dashboardPath(d.id)) })),
      ...all("reports", (r) => ({ id: `report:${r.id}`, name: r.name, secondary: "subscription", category: "Subscriptions", icon: "R", open: () => onNavigate(`Reports:open:${r.id}`) })),
      ...all("answers", (a) => ({ id: `answer:${a.slug}`, name: a.title, secondary: "opens in the simple view", category: "Answers", icon: "A", open: () => window.location.assign(`/simple/a/${encodeURIComponent(a.slug)}`) })),
      ...all("queries", (q) => ({
        id: `query:${q.name}`, name: q.name, secondary: q.sql.replace(/\s+/g, " ").slice(0, 90), category: "Saved queries", icon: "Q",
        open: () => { onNavigate("Query"); window.__havn_prefill_query = { sql: q.sql, name: q.name }; window.dispatchEvent(new Event("havn-prefill-query")); },
      })),
      ...all("jobs", (j) => ({ id: `job:${j.id}`, name: j.name, secondary: "job", category: "Jobs", icon: "J", open: () => onNavigate("Orchestration") })),
      ...all("users", (u) => ({ id: `user:${u.username}`, name: u.display_name || u.username, secondary: `${u.username}, ${u.role}`, category: "Users", icon: "U", open: () => onNavigate("Settings:users") })),
      ...settingsFor({ can, signInOn }).map((s) => ({ id: `setting:${s.id}`, name: s.name, secondary: `Settings, ${s.group.toLowerCase()}`, words: s.words, category: "Settings", icon: "S", open: () => onNavigate(`Settings:${s.id}`) })),
    ];
  }, [found, can, signInOn, onNavigate]);
}
