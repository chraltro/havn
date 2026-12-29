import React, { useEffect, useState } from "react";
import { rememberView, simpleConfig, simpleDashboardPath } from "../simple/entry";
import { withFilters } from "../filterAddress";
import { Icon } from "./icons";

/** Whether the project has the simple view on (`simple_view.enabled`). With `ask` false the server is not asked. */
export function useSimpleViewEnabled(ask = true) {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    if (!ask) return;
    let stopped = false;
    simpleConfig().then((c) => !stopped && setEnabled(!!c?.enabled), () => {});
    return () => {
      stopped = true;
    };
  }, [ask]);
  return enabled;
}

/** The way to the simple view. Renders nothing where the project has it off. */
export function SimpleViewLink({ className }) {
  if (!useSimpleViewEnabled()) return null;
  return (
    <a className={className} href="/simple" onClick={() => rememberView("simple")} title="Open the simple view">
      <Icon name="sign" />
      Simple view
    </a>
  );
}

/** The way to one dashboard as the simple view shows it. The caller says whether the project has that view on. */
export function SimpleDashboardLink({ id, filters, style, className, onClick }) {
  return (
    <a
      className={className}
      style={style}
      href={withFilters(simpleDashboardPath(id), filters || {})}
      title="Open this dashboard in the simple view"
      aria-label="Show in simple view"
      onClick={(e) => {
        rememberView("simple");
        onClick?.(e);
      }}
    >
      <span className="havn-wide-only">Show in simple view</span>
      <span className="havn-phone-only">Simple view</span>
    </a>
  );
}
