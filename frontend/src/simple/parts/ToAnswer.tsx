import { useMemo, type ReactNode } from "react";
import { ChartActions } from "../../charts/Card";
import { useCopy } from "../context";
import { navigate } from "../route";

/** A press on a chart reads it, so where its tile leads is offered on what the press brings up. */
export default function ToAnswer({ href, state, children }: { href?: string | null; state?: unknown; children: ReactNode }) {
  const { t } = useCopy();
  const actions = useMemo(() => (href ? () => [{ label: t("tile.open"), run: () => navigate(href, { top: true, state }) }] : null), [href, state, t]);
  return <ChartActions.Provider value={actions}>{children}</ChartActions.Provider>;
}
