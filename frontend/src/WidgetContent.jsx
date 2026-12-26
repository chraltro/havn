import React, { useMemo, useState } from "react";
import Kpi from "./charts/Kpi";
import SeriesChart from "./charts/SeriesChart";
import SavedChart, { displayNames, withoutNulls } from "./charts/SavedChart";
import SortableTable from "./SortableTable";

/*
 * What a widget shows, the same on the canvas, on a published page and in the
 * preview of its editor.
 */

// ---------------------------------------------------------------------------
// Markdown renderer (minimal — headings, bold, italic, code, links, lists)
// ---------------------------------------------------------------------------

function renderMarkdown(text) {
  if (!text) return null;
  const lines = text.split("\n");
  const elements = [];
  let inList = false;
  let listItems = [];

  function flushList() {
    if (listItems.length > 0) {
      elements.push(<ul key={`list-${elements.length}`} style={{ margin: "4px 0", paddingLeft: 20 }}>{listItems}</ul>);
      listItems = [];
      inList = false;
    }
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    // Heading
    const hm = line.match(/^(#{1,3})\s+(.*)$/);
    if (hm) {
      flushList();
      const level = hm[1].length;
      const Tag = `h${level}`;
      elements.push(<Tag key={i} style={{ margin: "8px 0 4px", fontSize: level === 1 ? "1.3em" : level === 2 ? "1.1em" : "1em" }}>{inlineFormat(hm[2])}</Tag>);
      continue;
    }
    // List item
    const li = line.match(/^[-*]\s+(.*)$/);
    if (li) {
      inList = true;
      listItems.push(<li key={i}>{inlineFormat(li[1])}</li>);
      continue;
    }
    flushList();
    if (line.trim() === "") {
      elements.push(<br key={i} />);
    } else {
      elements.push(<p key={i} style={{ margin: "4px 0" }}>{inlineFormat(line)}</p>);
    }
  }
  flushList();
  return elements;
}

function inlineFormat(text) {
  // Bold, italic, code, links
  const parts = [];
  let remaining = text;
  let key = 0;
  const re = /(\*\*(.+?)\*\*)|(\*(.+?)\*)|(`(.+?)`)|(\[(.+?)\]\((.+?)\))/g;
  let lastIndex = 0;
  let match;
  while ((match = re.exec(remaining)) !== null) {
    if (match.index > lastIndex) {
      parts.push(remaining.slice(lastIndex, match.index));
    }
    if (match[2]) parts.push(<strong key={key++}>{match[2]}</strong>);
    else if (match[4]) parts.push(<em key={key++}>{match[4]}</em>);
    else if (match[6]) parts.push(<code key={key++} style={{ background: "var(--havn-bg-secondary)", padding: "1px 4px", borderRadius: 3, fontSize: "0.9em" }}>{match[6]}</code>);
    else if (match[8]) parts.push(<a key={key++} href={match[9]} target="_blank" rel="noopener noreferrer" style={{ color: "var(--havn-accent)" }}>{match[8]}</a>);
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < remaining.length) parts.push(remaining.slice(lastIndex));
  return parts.length > 0 ? parts : text;
}

function PaginatedTable({ columns, rows, conditionalRules, showSummary }) {
  const [page, setPage] = useState(0);
  const pageSize = 50;
  const totalPages = Math.ceil(rows.length / pageSize);
  const pagedRows = rows.slice(page * pageSize, (page + 1) * pageSize);

  // The widget body is height-bounded, so the table fills it and scrolls
  // inside with its header pinned. No scroll wrapper of our own around it:
  // a second scroller takes the sticky header away with the rows.
  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0 }}>
      <SortableTable fill columns={columns} rows={pagedRows} conditionalRules={conditionalRules} showSummary={showSummary} />
      {totalPages > 1 && (
        <div style={st.pagination}>
          <button style={st.pageBtn} disabled={page === 0} onClick={() => setPage(p => p - 1)} aria-label="Previous page">‹</button>
          <span style={st.pageInfo}>{page + 1} / {totalPages}</span>
          <button style={st.pageBtn} disabled={page >= totalPages - 1} onClick={() => setPage(p => p + 1)} aria-label="Next page">›</button>
          <span style={st.pageCount}>{rows.length} rows</span>
        </div>
      )}
    </div>
  );
}

/** Widgets that show what they are given and have no query. */
export const isStill = (widget) => ["text", "image", "divider"].includes(widget.widget_type);

function Still({ widget }) {
  const config = widget.config || {};
  if (widget.widget_type === "divider") return <hr style={{ border: "none", borderTop: "1px solid var(--havn-border)", margin: "auto 0", width: "100%" }} />;
  if (widget.widget_type === "image") {
    if (!config.image_url) return <div style={st.missing}>No image configured</div>;
    return <img src={config.image_url} alt={widget.title || "Image"} style={{ objectFit: config.fit || "contain", width: "100%", height: "100%", minHeight: 0, display: "block" }} />;
  }
  // Older notes keep their text where a query would be.
  return <div style={st.text}>{renderMarkdown(config.content || widget.sql_query || "*No content*")}</div>;
}

/**
 * The result of a widget, drawn. `onPick` is called with the column and the
 * cell of a mark that was clicked, as the query returned them.
 */
export default function WidgetContent({ widget, data, onPick }) {
  return isStill(widget) ? <Still widget={widget} /> : <Result widget={widget} data={data} onPick={onPick} />;
}

function Result({ widget, data, onPick }) {
  const { widget_type: type, chart_type: form } = widget;
  const config = widget.config || {};
  const rows = useMemo(() => withoutNulls(data.rows, config.nullHandling), [data.rows, config.nullHandling]);
  if (type === "kpi") return <Kpi columns={data.columns} rows={data.rows} config={config} />;
  if (type === "chart") {
    const { series, labels, grain } = data.tile ?? {};
    // A percentage and an amount have an axis each, which rows alone do not say.
    if (series && (new Set(series.map((s) => s.panel)).size > 1 || series.some((s) => s.axis))) {
      const word = (n) => labels?.[n] || n;
      return (
        <div style={st.chart}>
          <SeriesChart
            rows={rows.map(([at, ...values]) => [String(at ?? ""), ...values])}
            series={series.map((s) => ({ ...s, name: word(s.name), mark: s.mark === "slice" ? "column" : s.mark }))}
            grain={form === "hbar" ? null : grain}
            config={{ ...config, seriesColors: config.seriesColors && Object.fromEntries(Object.entries(config.seriesColors).map(([k, v]) => [word(k), v])) }}
            name={widget.title || data.tile.title || ""}
            locale="en"
            height={40}
            fill
          />
        </div>
      );
    }
    const own = labels ? { ...config, _visual: { ...config._visual, columnDisplayNames: { ...labels, ...config._visual?.columnDisplayNames } } } : config;
    return (
      <div style={st.chart}>
        <SavedChart type={form} columns={data.columns} rows={data.rows} config={own} every={!!series} name={widget.title || ""} height={40} fill onPick={onPick} />
      </div>
    );
  }
  const columns = displayNames(data.columns, config);
  if (type === "table") return <PaginatedTable columns={columns} rows={rows} conditionalRules={config.conditionalRules} showSummary={config.showSummary} />;
  return <SortableTable fill columns={columns} rows={rows} />;
}

const st = {
  chart: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column", padding: "10px 14px 8px" },
  text: { padding: 12, fontSize: 14, color: "var(--havn-text)", overflow: "auto", flex: 1 },
  missing: { display: "flex", alignItems: "center", justifyContent: "center", flex: 1, opacity: 0.4, fontSize: 13 },
  pagination: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    padding: "4px 10px",
    borderTop: "1px solid var(--havn-border)",
    flexShrink: 0,
    fontSize: 12,
  },
  pageBtn: {
    background: "none",
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "2px 8px",
    fontSize: 13,
    lineHeight: 1,
  },
  pageInfo: { color: "var(--havn-text)", fontWeight: 500, fontSize: 12 },
  pageCount: { color: "var(--havn-text-secondary)", fontSize: 11, marginLeft: "auto" },
};
