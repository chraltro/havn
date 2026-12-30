import { $locale } from "../words";
import React, { useContext } from "react";
import DashboardContext from "../DashboardContext";
import { PaperContext } from "../print/onPaper";
import { filterOf } from "./onPage";
import Slicer from "./Slicer";
import { say } from "./words";

/** A filter of the dashboard as a widget on its page. `named` is false where the title bar says its name. */
export default function FilterWidget({ widget, named = true }) {
  const board = useContext(DashboardContext);
  const paper = useContext(PaperContext);
  const filter = filterOf(widget, board?.dashboard?.filters);
  if (!filter) return <div className="hv-slicer"><span className="hv-slicer-note">{say($locale(), "gone")}</span></div>;
  return (
    <div style={{ height: "100%", boxSizing: "border-box", padding: "12px 14px" }}>
    <Slicer
      filter={{ ...filter, label: widget.title || filter.label }}
      value={board.globalFilters[filter.column] ?? null}
      unseen={!!board.readOnly && !(filter.column in board.globalFilters) && board.dashboard.starts?.[filter.column] === null && !board.emptied?.has(filter.column)}
      set={paper ? undefined : (value) => board.setFilter(filter.column, value)}
      load={board.loadChoices && (() => board.loadChoices(filter))}
      locale={$locale()}
      named={named}
    />
    </div>
  );
}
