import React from "react";
import { clickable } from "../a11y";
import { st } from "./styles";

/** Lightweight markdown rendering: headings, **bold**, `code`, ```blocks```, tables, links, and - lists. */
export function renderMarkdown(text, actions) {
  if (!text) return null;
  const parts = [];
  const fenced = text.split(/(```[\s\S]*?```)/g);
  for (const segment of fenced) {
    if (segment.startsWith("```") && segment.endsWith("```")) {
      const inner = segment.slice(3, -3).replace(/^[^\n]*\n/, "");
      parts.push(<code key={parts.length} style={st.codeBlock}>{inner}</code>);
    } else {
      const lines = segment.split("\n");
      // Detect table blocks (consecutive lines starting with |)
      let li = 0;
      while (li < lines.length) {
        // Collect table rows
        if (/^\s*\|/.test(lines[li])) {
          const tableLines = [];
          while (li < lines.length && /^\s*\|/.test(lines[li])) {
            tableLines.push(lines[li]);
            li++;
          }
          parts.push(renderTable(tableLines, parts.length, actions));
          continue;
        }
        if (li > 0 && parts.length > 0 && !React.isValidElement(parts[parts.length - 1])) {
          parts.push(<br key={`br-${parts.length}`} />);
        } else if (li > 0) {
          parts.push(<br key={`br-${parts.length}`} />);
        }
        const line = lines[li];
        const headingMatch = line.match(/^(#{1,6})\s+(.+)$/);
        if (headingMatch) {
          const level = headingMatch[1].length;
          parts.push(
            <span key={parts.length} style={st.heading(level)}>
              {renderInline(headingMatch[2], parts.length, actions)}
            </span>
          );
        } else if (/^(\s*[-*]\s)/.test(line)) {
          parts.push(<span key={parts.length} style={st.listItem}>{renderInline(line, parts.length, actions)}</span>);
        } else {
          parts.push(<span key={parts.length}>{renderInline(line, parts.length, actions)}</span>);
        }
        li++;
      }
    }
  }
  return parts;
}

/** Render a markdown table from lines like | col1 | col2 | */
function renderTable(lines, keyBase, actions) {
  if (lines.length === 0) return null;
  const parseRow = (line) =>
    line.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((c) => c.trim());
  const headerCells = parseRow(lines[0]);
  // Skip separator row (e.g., |---|---|)
  const startIdx = lines.length > 1 && /^[\s|:-]+$/.test(lines[1]) ? 2 : 1;
  const bodyRows = lines.slice(startIdx).map(parseRow);
  return (
    <table key={keyBase} style={st.table}>
      <thead>
        <tr>
          {headerCells.map((cell, i) => (
            <th key={i} style={st.th}>{renderInline(cell, `${keyBase}-h${i}`, actions)}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {bodyRows.map((row, ri) => (
          <tr key={ri}>
            {row.map((cell, ci) => (
              <td key={ci} style={st.td}>{renderInline(cell, `${keyBase}-${ri}-${ci}`, actions)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// File extensions to detect as linkable paths
const _FILE_EXT_RE = /\.(?:sql|py|yml|yaml|json|csv|parquet|md|txt|toml|cfg|env|dpnb)$/;

// A file or table name in a message: a mouse click or Enter/Space opens it.
export function linkProps(open, label) {
  return { onClick: open, ...clickable(open, label) };
}

function renderInline(text, keyBase, actions) {
  // First pass: handle [label](url) links, **bold**, and `code`.
  const tokens = [];
  const re = /(\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*(.+?)\*\*|`([^`]+)`)/g;
  let last = 0;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) tokens.push({ type: "plain", text: text.slice(last, m.index) });
    if (m[2] && m[3]) {
      tokens.push({ type: "link", text: m[2], href: m[3] });
    } else if (m[4]) {
      tokens.push({ type: "bold", text: m[4] });
    } else if (m[5]) {
      tokens.push({ type: "code", text: m[5] });
    }
    last = re.lastIndex;
  }
  if (last < text.length) tokens.push({ type: "plain", text: text.slice(last) });

  // Second pass: within plain text, detect file paths and table references
  const parts = [];
  let ki = 0;
  for (const token of tokens) {
    if (token.type === "link") {
      parts.push(
        <a
          key={`${keyBase}-l-${ki++}`}
          href={token.href}
          target="_blank"
          rel="noopener noreferrer"
          style={st.mdLink}
        >
          {token.text}
        </a>
      );
    } else if (token.type === "bold") {
      parts.push(<strong key={`${keyBase}-b-${ki++}`} style={{ fontWeight: 600 }}>{renderInline(token.text, `${keyBase}-b-${ki}`, actions)}</strong>);
    } else if (token.type === "code") {
      const link = _tryLink(token.text, keyBase, ki, actions);
      if (link) { parts.push(link); ki++; }
      else { parts.push(<code key={`${keyBase}-c-${ki++}`} style={st.inlineCode}>{token.text}</code>); }
    } else {
      // Scan plain text for bare file paths and table refs
      const linkRe = /((?:[\w./-]+\/)+[\w.-]+\.(?:sql|py|yml|yaml|json|csv|parquet|md|txt|toml|cfg|env|dpnb))|\b((?:landing|bronze|silver|gold)\.([\w]+))\b/g;
      let pLast = 0;
      let pm;
      while ((pm = linkRe.exec(token.text)) !== null) {
        if (pm.index > pLast) parts.push(token.text.slice(pLast, pm.index));
        if (pm[1] && actions?.onOpenFile) {
          const p = pm[1];
          parts.push(
            <span key={`${keyBase}-f-${ki++}`} style={st.fileLink} {...linkProps(() => actions.onOpenFile(p), `Open ${p}`)}>{p}</span>
          );
        } else if (pm[2] && actions?.onSelectTable) {
          const schema = pm[2].split(".")[0];
          const table = pm[3];
          const ref = pm[2];
          parts.push(
            <span key={`${keyBase}-t-${ki++}`} style={st.tableLink} {...linkProps(() => actions.onSelectTable(schema, table), `Show table ${ref}`)}>{ref}</span>
          );
        } else {
          parts.push(pm[0]);
        }
        pLast = linkRe.lastIndex;
      }
      if (pLast < token.text.length) parts.push(token.text.slice(pLast));
    }
  }
  return parts;
}

/** Check if a code-backtick string is a linkable file path or table ref. */
function _tryLink(code, keyBase, index, actions) {
  // File path inside backticks
  if (_FILE_EXT_RE.test(code) && code.includes("/") && actions?.onOpenFile) {
    return (
      <code key={`${keyBase}-fc-${index}`} style={{ ...st.inlineCode, ...st.fileLinkCode }} {...linkProps(() => actions.onOpenFile(code), `Open ${code}`)}>
        {code}
      </code>
    );
  }
  // Table reference inside backticks (schema.table)
  const tableMatch = code.match(/^(landing|bronze|silver|gold)\.([\w]+)$/);
  if (tableMatch && actions?.onSelectTable) {
    return (
      <code key={`${keyBase}-tc-${index}`} style={{ ...st.inlineCode, ...st.tableLinkCode }} {...linkProps(() => actions.onSelectTable(tableMatch[1], tableMatch[2]), `Show table ${code}`)}>
        {code}
      </code>
    );
  }
  return null;
}
