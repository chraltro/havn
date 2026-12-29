import type { CSSProperties, ReactNode } from "react";
import "./charts.css";

const HEADING = /^(#{1,3})\s+(.*)$/;
const BULLET = /^\s*[-*]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const INLINE = /\*\*(.+?)\*\*|\*(\S(?:.*?\S)?)\*(?!\w)|`(.+?)`|\[(.+?)\]\((.+?)\)/g;
/** Where a note may lead: a page, an address in havn or a mail, and never a script. */
const SAFE = /^(https?:\/\/|mailto:|\/(?!\/)|#)/i;

function inline(text: string): ReactNode {
  const parts: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    if (m.index > at) parts.push(text.slice(at, m.index));
    const [whole, bold, stressed, code, label, url] = m;
    if (bold) parts.push(<strong key={at}>{bold}</strong>);
    else if (stressed) parts.push(<em key={at}>{stressed}</em>);
    else if (code) parts.push(<code key={at}>{code}</code>);
    else if (SAFE.test(url!)) parts.push(<a key={at} href={url} target="_blank" rel="noopener noreferrer">{label}</a>);
    else parts.push(whole);
    at = m.index + whole.length;
  }
  if (at < text.length) parts.push(text.slice(at));
  return parts;
}

/** How a note looks, as its widget keeps it. */
export interface NoteLook {
  noteSize?: string | null;
  noteAlign?: string | null;
  noteColor?: string | null;
}

/** How large a note is written, against the usual text where it stands. */
const SIZES: Record<string, string> = { small: "0.85em", large: "1.45em", huge: "2.3em" };

function noteStyle(look?: NoteLook | null): CSSProperties | undefined {
  if (!look) return undefined;
  const size = SIZES[look.noteSize ?? ""];
  return {
    ...(size && { fontSize: size, lineHeight: look.noteSize === "small" ? undefined : 1.3 }),
    ...(["center", "right"].includes(look.noteAlign ?? "") && { textAlign: look.noteAlign as "center" }),
    ...(look.noteColor && { color: look.noteColor }),
  };
}

/** The text of a note, the same wherever it is read: headings, lists, links, bold and code. */
export default function Note({ text, look }: { text: string; look?: NoteLook | null }) {
  const out: ReactNode[] = [];
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!;
    const heading = HEADING.exec(line);
    const kind = BULLET.test(line) ? BULLET : NUMBERED.test(line) ? NUMBERED : null;
    if (heading) {
      const Tag = `h${heading[1]!.length + 2}` as "h3" | "h4" | "h5";
      out.push(<Tag key={i}>{inline(heading[2]!)}</Tag>);
    } else if (kind) {
      const items = [];
      const first = i;
      for (; i < lines.length && kind.test(lines[i]!); i++) items.push(<li key={i}>{inline(kind.exec(lines[i]!)![1]!)}</li>);
      i--;
      out.push(kind === BULLET ? <ul key={first}>{items}</ul> : <ol key={first} start={parseInt(line.trim(), 10)}>{items}</ol>);
    } else if (line.trim()) out.push(<p key={i}>{inline(line)}</p>);
    // One empty line parts two paragraphs; more of them give more room.
    else if (i && !lines[i - 1]!.trim()) out.push(<br key={i} />);
  }
  return <div className="hv-note" style={noteStyle(look)}>{out}</div>;
}
