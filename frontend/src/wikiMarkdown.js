/**
 * Markdown to HTML for the Wiki tab.
 *
 * The pages are the files the website is built from, so this follows the parts
 * of Python-Markdown they use: wrapped paragraphs, nested lists, fenced code
 * (also inside list items), tables, quotes and `!!! note` boxes. Heading ids
 * match the website's, so `page.md#section` links work in both places.
 */

const STYLE = {
  h1: 'color:var(--havn-text);font-size:26px;margin:0 0 16px;padding-bottom:8px;border-bottom:1px solid var(--havn-border-light)',
  h2: 'color:var(--havn-text);font-size:20px;margin:24px 0 10px;padding-bottom:6px;border-bottom:1px solid var(--havn-border)',
  h3: 'color:var(--havn-text);font-size:16px;margin:20px 0 8px',
  h4: 'color:var(--havn-text);font-size:14px;font-weight:600;margin:16px 0 6px',
  p: 'margin:8px 0;line-height:1.6',
  ul: 'margin:8px 0;padding-left:24px',
  ol: 'margin:8px 0;padding-left:24px;list-style-type:decimal',
  li: 'margin:4px 0',
  pre: 'background:var(--havn-bg-tertiary);padding:12px;border-radius:var(--havn-radius-lg);overflow-x:auto;border:1px solid var(--havn-border)',
  code: 'background:var(--havn-btn-bg);padding:2px 6px;border-radius:3px;font-size:0.9em;font-family:var(--havn-font-mono)',
  table: 'border-collapse:collapse;width:100%;margin:12px 0',
  th: 'padding:6px 12px;border:1px solid var(--havn-border);font-weight:600;background:var(--havn-bg-secondary);text-align:left',
  td: 'padding:6px 12px;border:1px solid var(--havn-border)',
  a: 'color:var(--havn-accent);text-decoration:none',
  box: 'margin:12px 0;padding:4px 16px;border-left:3px solid var(--havn-accent);background:var(--havn-bg-secondary)',
};

const open = (tag, attrs = '') => `<${tag}${attrs} style="${STYLE[tag]}">`;

function escapeHtml(s) {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/** The id Python-Markdown's toc extension gives a heading. */
export function headingId(text) {
  return text
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[`*]/g, '')
    .normalize('NFKD').replace(/[^\x00-\x7f]/g, '') // eslint-disable-line no-control-regex
    .replace(/[^\w\s-]/g, '').trim().toLowerCase()
    .replace(/[-\s]+/g, '-');
}

function link(text, url) {
  if (/^#/.test(url)) return `<a href="${url}" data-wiki-anchor="${url.slice(1)}" style="${STYLE.a}">${text}</a>`;
  if (/^(https?:\/\/|mailto:|\/)/i.test(url)) return `<a href="${url}" style="${STYLE.a}" target="_blank" rel="noreferrer">${text}</a>`;
  const [page, anchor = ''] = url.replace(/^\.\//, '').split('#');
  const slug = page.replace(/\.md$/, '');
  return `<a href="#wiki/${slug}${anchor && `#${anchor}`}" data-wiki-slug="${slug}" data-wiki-anchor="${anchor}" style="${STYLE.a}">${text}</a>`;
}

function inline(text) {
  // Code spans come out first so that nothing else rewrites their contents.
  const spans = [];
  const html = escapeHtml(text.replace(/(`+)(.+?)\1/gs, (_, _ticks, code) => {
    spans.push(`<code style="${STYLE.code}">${escapeHtml(code.trim())}</code>`);
    return `\u0000${spans.length - 1}\u0000`;
  }))
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) => link(label, url))
    .replace(/\*\*(.+?)\*\*/gs, '<strong style="color:var(--havn-text)">$1</strong>')
    .replace(/(^|[^\w*])\*(\S(?:.*?\S)?)\*(?![\w*])/gs, '$1<em>$2</em>');
  return html.replace(/\u0000(\d+)\u0000/g, (_, i) => spans[Number(i)]); // eslint-disable-line no-control-regex
}

/** Split a table row at its pipes, but not at `\|` or inside a code span. */
function cells(row) {
  const parts = [''];
  let ticks = '';
  const body = row.trim().replace(/^\|/, '').replace(/\|$/, '');
  for (const token of body.match(/\\\||`+|[^\\`|]+|[\s\S]/g) || []) {
    if (token[0] === '`') ticks = ticks ? (ticks === token ? '' : ticks) : token;
    if (token === '|' && !ticks) parts.push('');
    else parts[parts.length - 1] += token === '\\|' ? '|' : token;
  }
  return parts.map((c) => c.trim());
}

const FENCE = /^```/;
const HEADING = /^(#{1,6}) +(.+?) *#*$/;
const ITEM = /^(\s*)([-*+]|\d+\.) +(.*)$/;
const TABLE_RULE = /^\s*\|?[\s:|-]*-[\s:|-]*\|[\s:|-]*$/;
const NOTE = /^!!! +(\w+)(?: +"(.*)")?/;
const indentOf = (line) => line.length - line.trimStart().length;
const dedent = (line, n) => line.slice(Math.min(n, indentOf(line)));

function blocks(lines, ids) {
  let html = '';
  let i = 0;
  const startsBlock = (n) => FENCE.test(lines[n]) || HEADING.test(lines[n]) || ITEM.test(lines[n])
    || /^>/.test(lines[n]) || NOTE.test(lines[n]) || (lines[n].includes('|') && TABLE_RULE.test(lines[n + 1] || ''));

  while (i < lines.length) {
    const line = lines[i];
    let m;
    if (!line.trim()) {
      i += 1;
    } else if (FENCE.test(line)) {
      const code = [];
      for (i += 1; i < lines.length && !FENCE.test(lines[i]); i += 1) code.push(lines[i]);
      i += 1;
      html += `${open('pre')}<code>${escapeHtml(code.join('\n'))}</code></pre>`;
    } else if ((m = HEADING.exec(line))) {
      const tag = `h${Math.min(m[1].length, 4)}`;
      let id = headingId(m[2]);
      const seen = ids.get(id) || 0;
      ids.set(id, seen + 1);
      if (seen) id = `${id}_${seen}`;
      html += `${open(tag, ` id="wiki-${id}"`)}${inline(m[2])}</${tag}>`;
      i += 1;
    } else if (line.includes('|') && TABLE_RULE.test(lines[i + 1] || '')) {
      const head = cells(line);
      html += `${open('table')}<tr>${head.map((c) => `${open('th')}${inline(c)}</th>`).join('')}</tr>`;
      for (i += 2; i < lines.length && lines[i].includes('|'); i += 1) {
        html += `<tr>${cells(lines[i]).map((c) => `${open('td')}${inline(c)}</td>`).join('')}</tr>`;
      }
      html += '</table>';
    } else if (/^>/.test(line)) {
      const quote = [];
      for (; i < lines.length && /^>/.test(lines[i]); i += 1) quote.push(lines[i].replace(/^> ?/, ''));
      html += `<blockquote style="${STYLE.box}">${blocks(quote, ids)}</blockquote>`;
    } else if ((m = NOTE.exec(line))) {
      const body = [];
      for (i += 1; i < lines.length && (!lines[i].trim() || indentOf(lines[i]) >= 4); i += 1) body.push(dedent(lines[i], 4));
      const title = m[2] ?? m[1][0].toUpperCase() + m[1].slice(1);
      html += `<div style="${STYLE.box}">${title && `<p style="${STYLE.p}"><strong style="color:var(--havn-text)">${inline(title)}</strong></p>`}${blocks(body, ids)}</div>`;
    } else if ((m = ITEM.exec(line))) {
      const base = m[1].length;
      const tag = /\d/.test(m[2]) ? 'ol' : 'ul';
      html += open(tag);
      while (i < lines.length && (m = ITEM.exec(lines[i])) && m[1].length === base && /\d/.test(m[2]) === (tag === 'ol')) {
        // An item runs until a line that is not indented, unless that line
        // continues its paragraph.
        const body = [m[3]];
        // The first continuation line says how deep the item is indented.
        let inner = 0;
        let blank = false;
        for (i += 1; i < lines.length; i += 1) {
          if (!lines[i].trim()) { blank = true; body.push(''); continue; }
          if (indentOf(lines[i]) <= base && (blank || startsBlock(i))) break;
          blank = false;
          inner = inner || Math.min(indentOf(lines[i]), base + 4);
          body.push(dedent(lines[i], inner));
        }
        const content = blocks(body, ids);
        // An item with nothing but one paragraph is set tight.
        const only = /^<p [^>]*>((?:(?!<p )[\s\S])*?)<\/p>/.exec(content);
        html += `${open('li')}${only ? only[1] + content.slice(only[0].length) : content}</li>`;
      }
      html += `</${tag}>`;
    } else {
      const text = [line.trim()];
      for (i += 1; i < lines.length && lines[i].trim() && !startsBlock(i); i += 1) text.push(lines[i].trim());
      html += `${open('p')}${inline(text.join('\n'))}</p>`;
    }
  }
  return html;
}

export function renderMarkdown(md) {
  return md ? blocks(md.replace(/\r\n/g, '\n').split('\n'), new Map()) : '';
}
