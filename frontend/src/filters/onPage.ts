import type { PageFilter } from "./words";

interface Placed {
  widget_type?: string;
  config?: Record<string, unknown> | null;
}

/** The filter a widget draws, while the dashboard has it. */
export const filterOf = (widget: Placed, filters: PageFilter[] | undefined | null): PageFilter | undefined =>
  widget.widget_type === "filter" ? filters?.find((f) => f.id === widget.config?.filter) : undefined;

/** The filters that stand nowhere on the page, and so in the strip over it. */
export const inStrip = <F extends PageFilter>(filters: F[], widgets: Placed[] | undefined | null): F[] =>
  filters.filter((f) => !widgets?.some((w) => w.widget_type === "filter" && w.config?.filter === f.id));
