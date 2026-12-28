import { useMemo, type ReactNode } from "react";
import { ChartActions } from "../../charts/Card";
import { useCopy } from "../context";
import { navigate } from "../route";

/** A press on a chart reads it, so where its tile leads is offered on what the press brings up. */
export default function ToAnswer({ href, children }: { href?: string | null; children: ReactNode }) {
  const { t } = useCopy();
  const actions = useMemo(() => (href ? () => [{ label: t("tile.open"), run: () => navigate(href, { top: true }) }] : null), [href, t]);
  return <ChartActions.Provider value={actions}>{children}</ChartActions.Provider>;
}
