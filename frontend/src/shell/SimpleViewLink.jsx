import React, { useEffect, useState } from "react";
import { rememberView, simpleConfig } from "../simple/entry";
import { Icon } from "./icons";

/** Whether the project has the simple view on (`simple_view.enabled`). */
export function useSimpleViewEnabled() {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    let stopped = false;
    simpleConfig().then((c) => !stopped && setEnabled(!!c?.enabled), () => {});
    return () => {
      stopped = true;
    };
  }, []);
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
