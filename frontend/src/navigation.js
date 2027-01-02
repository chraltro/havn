/*
 * Section-based navigation: the destinations in the nav rail, their sub-tabs,
 * and the URL for each tab. Kept apart from App.jsx so it can be tested
 * without mounting the app.
 */
import { $t } from "./words";
import { together } from "./parts";


// Destinations in the nav rail. `slug` is the URL segment; `aliases` keep the
// pre-rail URLs (/develop, /explore, /configure) working. A section with no
// tabs is a single page whose tab id is the section id.
export const SECTIONS = [
  { id: "Overview", label: "Home", slug: "", icon: "home", tabs: [] },
  { id: "Build", label: "Build", slug: "build", aliases: ["develop"], icon: "code", tabs: ["Editor", "Orchestration", "Git", "Tidy up models"] },
  { id: "Data", label: "Data", slug: "data", aliases: ["explore"], icon: "data", tabs: ["Query", "Ask", "Tables", "DAG", "Docs", "Dashboards", "Reports", "Data Sources"] },
  { id: "Observe", label: "Observe", slug: "observe", icon: "pulse", tabs: ["Quality", "Performance", "Live", "Unit Tests", "Schema drift", "Diff", "Runs", "What havn did"] },
  { id: "Ship", label: "Ship", slug: "ship", icon: "ship", tabs: [] },
  { id: "Configure", label: "Settings", slug: "settings", aliases: ["configure"], icon: "gear", secondary: true, tabs: ["Settings", "Masking", ...(together.tabs?.Governance ? ["Governance"] : []), "Wiki"] },
];

// What these pages are for takes more than reading. Somebody without the
// permission is not shown the page: the server would refuse what it does.
export const TAB_NEEDS = {
  Orchestration: "execute", Git: "write", "Tidy up models": "write", Reports: "write", "Data Sources": "execute", Ship: "write", Masking: "write",
  "What havn did": "manage_users",
};

// What each tab is called, and what it is for. "Reports" are the meeting reports of the simple view.
const CALLED = [
  { id: "Editor", label: "Editor", hint: "Models, scripts and notebooks" },
  { id: "Orchestration", label: "Orchestration", hint: "Jobs and when they run" },
  { id: "Git", label: "Git", hint: "Commits, branches and reviews" },
  { id: "Tidy up models", label: "Tidy up", hint: "Models that could be one, and models nobody reads" },
  { id: "Query", label: "Query", hint: "Run SQL against the warehouse" },
  { id: "Ask", label: "Ask", hint: "Ask in plain words, answered from the metrics" },
  { id: "Tables", label: "Tables", hint: "Every table with its columns and a sample" },
  { id: "DAG", label: "DAG", hint: "How the models depend on each other" },
  { id: "Docs", label: "Docs", hint: "The project's models, documented" },
  { id: "Dashboards", label: "Dashboards", hint: "Charts and figures" },
  { id: "Data Sources", label: "Data Sources", hint: "What is loaded, and from where" },
  { id: "Quality", label: "Quality", hint: "Every check with its result" },
  { id: "Performance", label: "Performance", hint: "Slow models, and advice" },
  { id: "Live", label: "Live", hint: "Models that keep themselves up to date" },
  { id: "Unit Tests", label: "Unit Tests", hint: "Models tested with fixed rows" },
  { id: "Schema drift", label: "Schema drift", hint: "Columns that changed in the sources" },
  { id: "Diff", label: "Diff", hint: "What a build would change" },
  { id: "Runs", label: "Runs", hint: "What has run, and how it went" },
  { id: "What havn did", label: "What havn did", hint: "What was asked, thought and done, and why" },
  { id: "Settings", label: "Settings", hint: "People, project and appearance" },
  { id: "Masking", label: "Masking", hint: "Columns that are hidden, and from whom" },
  { id: "Governance", label: "Governance", hint: "Who sees which rows" },
  { id: "Wiki", label: "Wiki", hint: "How havn works" },
  { id: "Reports", label: "Subscriptions", hint: "Dashboards sent by e-mail or Slack" },
];
export const tabName = (tab) => $t(CALLED.find((c) => c.id === tab)?.label ?? SECTIONS.find((s) => s.id === tab)?.label ?? tab);

/** Pages for now and then: they stand under More, and the search finds them. */
export const TUCKED = new Set(["Ask", "Docs", "Reports", "Live", "Unit Tests", "Schema drift", "Diff"]);

/** Whether ``can`` allows what the page behind ``tab`` is for. */
export const tabAllowed = (tab, can) => !TAB_NEEDS[tab] || can(TAB_NEEDS[tab]);

/** The sections with the pages ``can`` allows. */
export function sectionsFor(can) {
  return SECTIONS
    .filter((s) => tabAllowed(s.id, can))
    .map((s) => ({ ...s, tabs: s.tabs.filter((t) => tabAllowed(t, can)) }));
}

// Quick lookup: tab name -> section id
export const TAB_TO_SECTION = {};
for (const s of SECTIONS) {
  if (s.tabs.length === 0) TAB_TO_SECTION[s.id] = s.id;
  for (const t of s.tabs) TAB_TO_SECTION[t] = s.id;
}

// Default tab for each section (first sub-tab or the section itself)
export const SECTION_DEFAULT = {};
for (const s of SECTIONS) {
  SECTION_DEFAULT[s.id] = s.tabs.length > 0 ? s.tabs[0] : s.id;
}

// Pages that have had another name, by the end of their old address.
const RENAMED = { sentinel: "Schema drift" };

const tabSlug = (tab) => tab.toLowerCase().replace(/\s+/g, "-");

// URL routing helpers
export function tabToPath(tab) {
  const section = SECTIONS.find((s) => s.id === TAB_TO_SECTION[tab]);
  if (!section || !section.slug) return "/";
  // A section's default tab lives at the section's own path.
  if (SECTION_DEFAULT[section.id] === tab) return `/${section.slug}`;
  return `/${section.slug}/${tabSlug(tab)}`;
}

export function pathToTab(pathname) {
  const parts = pathname.replace(/^\/+|\/+$/g, "").toLowerCase().split("/").filter(Boolean);
  if (parts.length === 0) return "Overview";
  const section = SECTIONS.find((s) => s.slug === parts[0] || (s.aliases || []).includes(parts[0]));
  if (!section) return "Overview";
  if (parts.length === 1) return SECTION_DEFAULT[section.id];
  // A tab that moved sections (e.g. /develop/data-sources) is still found.
  const tab = RENAMED[parts[1]] || section.tabs.find((t) => tabSlug(t) === parts[1])
    || SECTIONS.flatMap((s) => s.tabs).find((t) => tabSlug(t) === parts[1]);
  return tab || SECTION_DEFAULT[section.id];
}

const segments = (pathname) => pathname.replace(/^\/+|\/+$/g, "").split("/").filter(Boolean);

/**
 * The path of one dashboard under the Dashboards tab, and of the list without
 * an id. `widget` opens that widget's editor; `edit` opens the dashboard ready
 * to be changed.
 */
export function dashboardPath(id, { widget, edit } = {}) {
  const list = tabToPath("Dashboards");
  if (!id) return list;
  const query = new URLSearchParams();
  if (widget) query.set("widget", widget);
  if (edit) query.set("edit", "1");
  const asked = query.toString();
  return `${list}/${encodeURIComponent(id)}${asked ? `?${asked}` : ""}`;
}

/** The id of the dashboard a path names, or null for every other path. */
export function pathToDashboard(pathname) {
  const parts = segments(pathname);
  if (parts.length !== 3 || parts[1].toLowerCase() !== tabSlug("Dashboards") || pathToTab(pathname) !== "Dashboards") return null;
  try {
    return decodeURIComponent(parts[2]);
  } catch {
    return null;
  }
}

/** The path a URL converges on: its tab's own, with the dashboard it names kept. */
export function canonicalPath(pathname) {
  const tab = pathToTab(pathname);
  return tab === "Dashboards" ? dashboardPath(pathToDashboard(pathname)) : tabToPath(tab);
}

// What each page is for, in the words the agent sidebar gets. A tab added above
// needs a line here (navigation.test.jsx).
const ABOUT = {
  Overview: "pipeline health, recent runs and what needs attention",
  Editor: "the project's files: SQL models, scripts, notebooks",
  Orchestration: "jobs and their schedules",
  Git: "commits, branches and reviews",
  "Tidy up models": "models that could be one, and models nobody reads",
  Query: "run SQL against the warehouse",
  Ask: "ask a question in plain words, answered from the defined metrics",
  Tables: "browse tables and views, their columns, a sample and a profile",
  DAG: "how the models depend on each other",
  Dashboards: "charts and tiles",
  Reports: "a dashboard sent by email or Slack on a schedule",
  "Data Sources": "connections to other systems and what they load",
  Quality: "every check with its result: assertions, contracts, unit tests, freshness, profiles, anomalies and schema drift",
  Performance: "slow models and advice",
  Live: "models that keep themselves up to date",
  "Unit Tests": "model tests with fixed rows in and out",
  "Schema drift": "changes in the columns of the tables that are loaded from outside",
  Diff: "what a transform would change",
  Runs: "the log of what has been run",
  "What havn did": "what was asked, what the language model thought, and what was done about it",
  Ship: "changes under review: what they touch, how the data moves, and whether they may go in",
  Settings: "project, users, environments and secrets",
  Masking: "columns whose values are hidden, and from whom",
  Governance: "row policies and classified columns",
  Wiki: "havn's documentation",
  Docs: "documentation made from this project's models",
};

/** What a page is for, in a few words: under its name in More and in the search. */
export const aboutTab = (tab) => $t(CALLED.find((c) => c.id === tab)?.hint ?? "");

/** Every page ``can`` allows, with its name and what it is for. */
export const pagesFor = (can) => sectionsFor(can).flatMap((s) => s.tabs).map((tab) => ({ tab, name: tabName(tab), about: aboutTab(tab) }));

/** The menu as the agent sidebar tells it to the agent, so that it names what the user can see. */
export function navigationForAgent() {
  return SECTIONS.map((s) => ({
    name: s.label,
    about: ABOUT[s.id] || "",
    tabs: s.tabs.map((t) => ({ name: tabName(t), about: ABOUT[t] || "" })),
  }));
}

/** What the user has open, sent with each message to the agent. */
export function placeForAgent({ activeTab, activeFile, dirty, selectedTable }) {
  const section = SECTIONS.find((s) => s.id === TAB_TO_SECTION[activeTab]);
  const place = { tab: section && !section.tabs.length ? section.label : activeTab, section: section?.label };
  // A file stays open behind the other tabs, but only the editor shows it.
  if (activeTab === "Editor" && activeFile) {
    place.file = activeFile;
    if (dirty) place.unsaved = true;
  }
  if (activeTab === "Tables" && selectedTable) place.table = selectedTable;
  return place;
}
