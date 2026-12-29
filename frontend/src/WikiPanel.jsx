import { useState, useEffect, useMemo, useRef } from 'react';
import Waiting from "./Waiting";
import { api } from './api';
import LoadError from './LoadError';
import { renderMarkdown } from './wikiMarkdown';
import usePhone from './usePhone';

export default function WikiPanel() {
  const phone = usePhone();
  const [pages, setPages] = useState([]);
  const [activePage, setActivePage] = useState(null);
  const [content, setContent] = useState(null);
  const [loading, setLoading] = useState(true);
  const [contentLoading, setContentLoading] = useState(false);
  const [contentError, setContentError] = useState(null);
  const [pagesError, setPagesError] = useState(null);
  const contentRequestRef = useRef(0);
  const anchorRef = useRef('');
  const mainRef = useRef(null);
  const [search, setSearch] = useState('');

  useEffect(() => { loadPages(); }, []);

  // A #wiki/<slug> or #wiki/<slug>#<heading> hash (set by "Open in new tab" or
  // an internal link) selects the initial page; otherwise fall back to the index.
  const initialTarget = () => {
    const m = (window.location.hash || '').match(/^#wiki\/([^#]+)(?:#(.+))?$/);
    return m ? { slug: decodeURIComponent(m[1]), anchor: m[2] } : {};
  };

  const loadPages = async () => {
    setLoading(true);
    setPagesError(null);
    try {
      const data = await api.listWikiPages();
      setPages(data || []);
      if (data && data.length > 0) {
        const wanted = initialTarget();
        const found = data.find(p => p.slug === wanted.slug);
        const start = found || data.find(p => p.slug === 'index') || data[0];
        loadContent(start.slug, found && wanted.anchor);
      }
    } catch (e) {
      console.error(e);
      setPagesError(e.message || 'Request failed');
    }
    setLoading(false);
  };

  // Links between pages load in place, and links to a heading scroll to it.
  const handleContentClick = (e) => {
    const a = e.target.closest('a[data-wiki-slug], a[data-wiki-anchor]');
    if (!a) return;
    e.preventDefault();
    const slug = a.getAttribute('data-wiki-slug');
    const anchor = a.getAttribute('data-wiki-anchor');
    if (slug && slug !== activePage) loadContent(slug, anchor);
    else scrollTo(anchor);
  };

  const scrollTo = (anchor) => {
    const heading = anchor && document.getElementById(`wiki-${anchor}`);
    if (heading) heading.scrollIntoView?.();
    else if (mainRef.current) mainRef.current.scrollTop = 0;
  };

  // Runs after the new page is in the document, so its headings exist.
  useEffect(() => {
    if (content && !contentLoading) scrollTo(anchorRef.current);
  }, [content, contentLoading]);

  const loadContent = async (slug, anchor) => {
    const myRequest = ++contentRequestRef.current;
    anchorRef.current = anchor || '';
    setActivePage(slug);
    setContentLoading(true);
    setContentError(null);
    try {
      const data = await api.getWikiPage(slug);
      if (myRequest !== contentRequestRef.current) return;
      setContent(data);
    } catch (e) {
      if (myRequest !== contentRequestRef.current) return;
      setContent(null);
      setContentError({ slug, message: e.message || 'Failed to load page.' });
    }
    setContentLoading(false);
  };

  const grouped = useMemo(() => {
    const groups = {};
    const filtered = pages.filter(p =>
      !search || p.title.toLowerCase().includes(search.toLowerCase()) || p.slug.includes(search.toLowerCase())
    );
    for (const p of filtered) {
      const cat = p.category || 'Other';
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(p);
    }
    return groups;
  }, [pages, search]);

  const handleOpenNewTab = () => {
    if (activePage) {
      // Open the in-app wiki route (not the raw JSON API) so the page renders.
      const url = `${window.location.origin}/settings/wiki#wiki/${activePage}`;
      window.open(url, '_blank');
    }
  };

  // One pane at a time on a phone: the list, or the page picked from it.
  const reading = phone && !!activePage;

  return (
    <div style={s.container}>
      {!reading && <div className="havn-one-pane" style={s.sidebar}>
        <div style={s.sidebarHeader}>
          <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--havn-text)', marginBottom: 8 }}>Wiki</div>
          <input style={s.search} placeholder="Search pages..." aria-label="Search wiki pages" value={search} onChange={e => setSearch(e.target.value)} />
        </div>
        <div style={s.sidebarContent}>
          {loading ? <p style={{ color: 'var(--havn-text-secondary)', padding: 16 }}><Waiting label="Loading the list of pages" /></p> :
            pagesError ? <LoadError what="pages" error={pagesError} onRetry={loadPages} style={{ margin: 8 }} /> :
            // The server lists the pages in the order of the docs navigation.
            Object.keys(grouped).map(cat => (
              <div key={cat}>
                <div style={s.category}>{cat}</div>
                {grouped[cat].map(p => (
                  <button
                    key={p.slug}
                    type="button"
                    style={s.pageLink(activePage === p.slug)}
                    aria-current={activePage === p.slug ? 'page' : undefined}
                    onClick={() => loadContent(p.slug)}
                  >
                    {p.title}
                  </button>
                ))}
              </div>
            ))
          }
        </div>
      </div>}
      {(!phone || reading) && <div className="havn-doc" style={s.main} ref={mainRef}>
        {phone && <button className="havn-back" type="button" onClick={() => { setActivePage(null); setContent(null); setContentError(null); }}>All pages</button>}
        {contentLoading ? <p style={{ color: 'var(--havn-text-secondary)' }}><Waiting label="Loading the page" /></p> : contentError ? (
          <div role="alert" style={{ color: 'var(--havn-text-secondary)', textAlign: 'center', marginTop: 60 }}>
            <p style={{ fontSize: 16, color: 'var(--havn-red)' }}>Couldn't load this page</p>
            <p style={{ fontSize: 13 }}>{contentError.message}</p>
            <button style={s.openBtn} onClick={() => loadContent(contentError.slug)}>Retry</button>
          </div>
        ) : content ? (
          <>
            <div style={s.mainHeader}>
              <span />
              <button style={s.openBtn} onClick={handleOpenNewTab}>Open in new tab</button>
            </div>
            <div style={{ color: 'var(--havn-text-secondary)', fontSize: 14, lineHeight: 1.7 }} onClick={handleContentClick} dangerouslySetInnerHTML={{ __html: renderMarkdown(content.content) }} />
          </>
        ) : (
          <div style={{ color: 'var(--havn-text-secondary)', textAlign: 'center', marginTop: 60 }}>
            <p style={{ fontSize: 16 }}>Select a page from the sidebar</p>
          </div>
        )}
      </div>}
    </div>
  );
}

const s = {
  container: { height: '100%', display: 'flex', background: 'var(--havn-bg)' },
  sidebar: { width: 250, borderRight: '1px solid var(--havn-border)', display: 'flex', flexDirection: 'column', flexShrink: 0 },
  sidebarHeader: { padding: '12px 16px', borderBottom: '1px solid var(--havn-border)' },
  sidebarContent: { flex: 1, overflow: 'auto', padding: '8px 0' },
  search: { width: '100%', padding: '6px 10px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 'var(--havn-radius-lg)', fontSize: 13, boxSizing: 'border-box' },
  category: { fontSize: 11, color: 'var(--havn-text-secondary)', textTransform: 'uppercase', padding: '12px 16px 4px', letterSpacing: '0.5px' },
  pageLink: (active) => ({
    display: 'block', width: '100%', textAlign: 'left', padding: '6px 16px', cursor: 'pointer', fontSize: 13,
    fontFamily: 'inherit', borderTop: 'none', borderRight: 'none', borderBottom: 'none',
    color: active ? 'var(--havn-accent)' : 'var(--havn-text-secondary)',
    background: active ? 'var(--havn-bg-secondary)' : 'transparent',
    borderLeft: active ? '2px solid var(--havn-accent)' : '2px solid transparent',
    textDecoration: 'none'
  }),
  main: { flex: 1, overflow: 'auto', padding: '24px 40px' },
  mainHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 },
  openBtn: { padding: '4px 12px', background: 'var(--havn-btn-bg)', color: 'var(--havn-text-secondary)', border: '1px solid var(--havn-btn-border)', borderRadius: 'var(--havn-radius)', cursor: 'pointer', fontSize: 12 },
};
