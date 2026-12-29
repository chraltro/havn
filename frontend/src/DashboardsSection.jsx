import React, { useState, useEffect, useRef } from "react";
import Waiting from "./Waiting";
import DashboardListPanel from "./DashboardListPanel";
import DashboardCanvas from "./DashboardCanvas";
import DashboardFilterManager from "./DashboardFilterManager";
import WidgetEditor from "./WidgetEditor";
import { BrandContext } from "./charts/brand";
import { DashboardProvider, useDashboard } from "./DashboardContext";
import { dashboardPath, pathToDashboard } from "./navigation";

/*
 * The Dashboards page (and the chrome-less embed view, #embed=true). A module
 * of its own so the dashboard code is fetched only when it is opened.
 */

/** The URL of the dashboard that is open, with what the page keeps in its query: the filters, and the widget in the editor. */
function writeUrl(id, widgetId, push) {
  const url = new URL(window.location.href);
  url.pathname = dashboardPath(id);
  if (!id) url.search = "";
  else if (widgetId) url.searchParams.set("widget", widgetId);
  else url.searchParams.delete("widget");
  url.searchParams.delete("edit");
  history[push ? "pushState" : "replaceState"]({ tab: "Dashboards" }, "", url.pathname + url.search + url.hash);
}

function DashboardsSection({ showConfirm, embedMode }) {
  const { dashboard, loadDashboard, closeDashboard, setEditMode } = useDashboard();
  const [editingWidget, setEditingWidget] = useState(null);
  const openRef = useRef(null);
  openRef.current = dashboard;

  // In embed mode, auto-load the dashboard from the hash and force view mode
  useEffect(() => {
    if (!embedMode) return;
    const hash = window.location.hash.replace(/^#/, "");
    const params = new URLSearchParams(hash);
    const dashId = params.get("dashboard");
    if (dashId && !dashboard) {
      loadDashboard(dashId).then(() => setEditMode(false));
    }
  }, [embedMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // The address decides what is open: /data/dashboards/<id> is one dashboard,
  // ?widget=<id> its editor on that widget, and ?edit=1 opens it ready to change.
  useEffect(() => {
    if (embedMode) return;
    let stopped = false;
    async function follow() {
      const id = pathToDashboard(window.location.pathname);
      const query = new URLSearchParams(window.location.search);
      const widgetId = query.get("widget");
      if (!id) {
        setEditingWidget(null);
        if (openRef.current) closeDashboard();
        return;
      }
      let shown = openRef.current;
      if (shown?.id !== id) {
        setEditingWidget(null);
        shown = await loadDashboard(id);
        if (stopped) return;
        // Back or forward was pressed while it loaded: the address has moved on.
        if (pathToDashboard(window.location.pathname) !== id) return follow();
        if (!shown) return writeUrl(null);
        if (query.get("edit")) setEditMode(true);
      }
      const widget = widgetId ? (shown.widgets || []).find((w) => w.id === widgetId) : null;
      setEditingWidget(widget || null);
      if ((widgetId && !widget) || query.get("edit")) writeUrl(id, widget?.id);
    }
    follow();
    window.addEventListener("popstate", follow);
    return () => {
      stopped = true;
      window.removeEventListener("popstate", follow);
    };
  }, [embedMode]); // eslint-disable-line react-hooks/exhaustive-deps

  async function open(id) {
    if (await loadDashboard(id)) writeUrl(id, null, true);
  }

  function close() {
    setEditingWidget(null);
    closeDashboard();
    if (!embedMode) writeUrl(null, null, true);
  }

  // A widget not yet saved has no id, and so no address.
  function edit(widget) {
    setEditingWidget(widget);
    if (dashboard) writeUrl(dashboard.id, widget?.id);
  }

  if (!dashboard) {
    if (embedMode) return <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100vh", color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font)" }}><Waiting label="Loading dashboard" /></div>;
    return <DashboardListPanel onOpenDashboard={open} showConfirm={showConfirm} />;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: 0 }}>
      <DashboardCanvas
        onBack={close}
        onEditWidget={embedMode ? undefined : edit}
        showConfirm={showConfirm}
        embedMode={embedMode}
      />
      {editingWidget?.widget_type === "filter" && !embedMode && (
        <DashboardFilterManager open={editingWidget.config?.filter} pageId={editingWidget.config?.page_id} showConfirm={showConfirm} onClose={() => edit(null)} />
      )}
      {editingWidget && editingWidget.widget_type !== "filter" && !embedMode && (
        <BrandContext.Provider value={dashboard?.theme?.base ?? null}>
          <WidgetEditor
            widget={editingWidget}
            onClose={() => edit(null)}
            onSave={() => edit(null)}
            showConfirm={showConfirm}
          />
        </BrandContext.Provider>
      )}
    </div>
  );
}

export default function DashboardsPage({ showConfirm, embedMode }) {
  return (
    <DashboardProvider>
      <DashboardsSection showConfirm={showConfirm} embedMode={embedMode} />
    </DashboardProvider>
  );
}
