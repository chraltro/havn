import { short } from './units';
import React, { useState, useEffect, useMemo, useRef } from 'react';
import Waiting from "./Waiting";
import { api } from './api';
import { $locale, $t } from './words';
import { useCan } from './AuthContext';
import { schemaWeight } from './schemaOrder';
import { sortData, useSortable } from './sorting';
import { usePipeline } from './PipelineContext';
import LoadError, { loadErrorMessage } from './LoadError';
import WideTable from './WideTable';
import AllChecks from './AllChecks';
import JudgePanel from './judge/JudgePanel';
import TidyPanel from './tidy/TidyPanel';
import { clockText } from "./timeAgo";

const SUB_TABS = ['All checks', 'Freshness', 'Profiles', 'Assertions', 'To go through', 'Contracts', 'Anomalies', 'Tidy up models'];

function SortTh({ label, sortKey, current, dir, onToggle, style }) {
  const active = current === sortKey;
  const arrow = active ? (dir === 'asc' ? ' \u25B4' : ' \u25BE') : '';
  // The sort control is a real button so it can be reached and used from the
  // keyboard; aria-sort on the header says which way the column is sorted.
  return (
    <th style={style} aria-sort={active ? (dir === 'asc' ? 'ascending' : 'descending') : undefined}>
      <button type="button" style={s.sortBtn} onClick={() => onToggle(sortKey)}>
        {label}<span aria-hidden="true">{arrow}</span>
      </button>
    </th>
  );
}

/** What the page calls a model's state. A model whose file is deleted is not fresh, whenever it was built. */
function freshLabel(m) {
  if (m.kind === "gone") return "File gone";
  if (m.is_stale) return "STALE";
  if (!m.last_run_at) return m.inlined ? "Inlined" : "Not built";
  return "FRESH";
}

export default function QualityPanel({ addOutput: addOutputProp, onNavigate, onQuery, onOpenFile, onModelsChanged } = {}) {
  const pipeline = usePipeline();
  const can = useCan();
  const canRun = can('execute');
  const addOutput = addOutputProp || pipeline.addOutput;
  const [tab, setTab] = useState('All checks');
  const [freshness, setFreshness] = useState([]);
  const [profiles, setProfiles] = useState([]);
  const [assertions, setAssertions] = useState([]);
  const [contracts, setContracts] = useState([]);
  const [contractHistory, setContractHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  // What is still on its way, for the one who waits.
  const [awaited, setAwaited] = useState([]);
  // The figures on top stand while they are read again; before the first answer there are none.
  const [known, setKnown] = useState(false);
  // Section -> message for each load that failed. A failed load leaves its list empty, which must not read as no data.
  const [loadErrors, setLoadErrors] = useState({});
  const [showHistory, setShowHistory] = useState(false);
  const [runningContracts, setRunningContracts] = useState(false);
  const [expandedProfile, setExpandedProfile] = useState(null);
  const [expandedContract, setExpandedContract] = useState(null);
  const [expandedAssertionModel, setExpandedAssertionModel] = useState(null);
  const [anomalies, setAnomalies] = useState([]);
  const [anomalyProfileHistory, setAnomalyProfileHistory] = useState({});
  const [expandedAnomaly, setExpandedAnomaly] = useState(null);
  const [watched, setWatched] = useState(null);

  useEffect(() => {
    if (tab === 'Anomalies' || tab === 'All checks') api.getWatchedNumbers().then(setWatched).catch(() => setWatched(null));
  }, [tab, anomalies]);

  // Filters
  const [freshnessFilter, setFreshnessFilter] = useState('');
  const [freshnessStatus, setFreshnessStatus] = useState('all');
  const [profileFilter, setProfileFilter] = useState('');
  const [judged, setJudged] = useState(null);
  const [assertionFilter, setAssertionFilter] = useState('');
  const [assertionStatus, setAssertionStatus] = useState('all');
  const [contractFilter, setContractFilter] = useState('');
  const [contractStatus, setContractStatus] = useState('all');
  const [anomalyFilter, setAnomalyFilter] = useState('');

  // Sorting
  const freshSort = useSortable('model');
  const profileSort = useSortable('model');
  const assertionSort = useSortable('model');
  const contractSort = useSortable('name');
  const historySort = useSortable('checked_at', 'desc');
  const anomalySort = useSortable('detected_at', 'desc');

  useEffect(() => { loadAll(); }, []);

  // Auto-refresh when pipeline completes
  useEffect(() => {
    const handler = () => loadAll();
    window.addEventListener("havn-data-changed", handler);
    return () => window.removeEventListener("havn-data-changed", handler);
  }, []);

  // Listen for sub-tab navigation (e.g., "Quality:Contracts:daily_sales" from OverviewPanel)
  useEffect(() => {
    const handler = (e) => {
      if (e.detail?.tab === 'Quality' && e.detail?.subTab) {
        const target = SUB_TABS.find(t => t.toLowerCase() === e.detail.subTab.toLowerCase());
        if (target) {
          setTab(target);
          setJudged(target === 'To go through' ? e.detail.filter : null);
          // Pre-fill the filter if provided
          if (e.detail.filter) {
            if (target === 'Contracts') setContractFilter(e.detail.filter);
            else if (target === 'Freshness') setFreshnessFilter(e.detail.filter);
            else if (target === 'Profiles') setProfileFilter(e.detail.filter);
            else if (target === 'Assertions') setAssertionFilter(e.detail.filter);
            else if (target === 'Anomalies') setAnomalyFilter(e.detail.filter);
          }
        }
      }
    };
    window.addEventListener('havn-subtab', handler);
    return () => window.removeEventListener('havn-subtab', handler);
  }, []);

  const loadAll = async () => {
    setLoading(true);
    try {
      const asked = {
        freshness: api.getFreshness(24), profiles: api.getProfiles(), assertions: api.getAssertions(10000),
        contracts: api.getContracts(), "earlier contracts": api.getContractHistory(), anomalies: api.getAnomalies(100),
      };
      setAwaited(Object.keys(asked));
      const settled = (name) => () => setAwaited((names) => names.filter((n) => n !== name));
      for (const [name, answer] of Object.entries(asked)) answer.then(settled(name), settled(name));
      const [f, p, a, c, ch, an] = await Promise.allSettled(Object.values(asked));
      setFreshness(f.status === 'fulfilled' ? (Array.isArray(f.value) ? f.value : []) : []);
      setProfiles(p.status === 'fulfilled' ? (p.value || []) : []);
      setAssertions(a.status === 'fulfilled' ? (a.value || []) : []);
      setContracts(c.status === 'fulfilled' ? (c.value || []) : []);
      setContractHistory(ch.status === 'fulfilled' ? (ch.value || []) : []);
      setAnomalies(an.status === 'fulfilled' ? (an.value || []) : []);
      const errors = {};
      for (const [key, r] of Object.entries({ freshness: f, profiles: p, assertions: a, contracts: c, history: ch, anomalies: an })) {
        if (r.status === 'rejected') errors[key] = loadErrorMessage(r.reason);
      }
      setLoadErrors(errors);
    } catch (e) { console.error(e); }
    setLoading(false);
    setKnown(true);
  };

  const handleRunContracts = async () => {
    setRunningContracts(true);
    try {
      await pipeline.runContracts();
      await loadAll();
    } catch (e) {
      addOutput('error', `Contracts failed: ${e.message}`);
      console.error(e);
    }
    setRunningContracts(false);
  };

  // Stats
  // The same models as on Home: those with a file, built or not, and no seeds.
  const totalModels = freshness.filter(m => (m.kind || "model") === "model").length;
  const staleModels = freshness.filter(m => m.is_stale).length;
  const passedAssertions = assertions.filter(a => a.passed === true).length;
  const waitingAssertions = assertions.filter(a => a.passed == null).length;
  const assertionRate = assertions.length > 0 && loadErrors.assertions === undefined ? Math.round((passedAssertions / assertions.length) * 100) : null;
  const passedContracts = contractHistory.filter(c => c.passed === true).length;
  const contractRate = contractHistory.length > 0 && loadErrors.history === undefined ? Math.round((passedContracts / contractHistory.length) * 100) : null;
  const anomalyCount = anomalies.filter((a) => !a.settled_at).length;

  // Each tab shows the errors of the loads it depends on in place of its table.
  const tabLoads = {
    'All checks': [['freshness data', loadErrors.freshness], ['assertions', loadErrors.assertions], ['contracts', loadErrors.contracts], ['contract run history', loadErrors.history], ['anomalies', loadErrors.anomalies]],
    Freshness: [['freshness data', loadErrors.freshness]],
    Profiles: [['profiles', loadErrors.profiles]],
    Assertions: [['assertions', loadErrors.assertions]],
    Contracts: [['contracts', loadErrors.contracts], ['contract run history', loadErrors.history]],
    Anomalies: [['anomalies', loadErrors.anomalies]],
  };
  const tabFailures = (tabLoads[tab] || []).filter(([, message]) => message !== undefined);
  const tabFailed = tabFailures.length > 0;

  // --- Anomalies: filter and sort ---
  const filteredAnomalies = useMemo(() => {
    let data = anomalies;
    if (anomalyFilter) data = data.filter(a => (a.model || '').toLowerCase().includes(anomalyFilter.toLowerCase()) || (a.metric || '').toLowerCase().includes(anomalyFilter.toLowerCase()));
    return sortData(data, anomalySort.sortKey, anomalySort.sortDir, (item, key) => {
      if (key === 'model') return item.model || '';
      if (key === 'metric') return item.metric || '';
      if (key === 'z_score') return Math.abs(item.z_score ?? 0);
      if (key === 'detected_at') return item.detected_at || '';
      return item[key];
    });
  }, [anomalies, anomalyFilter, anomalySort.sortKey, anomalySort.sortDir]);

  // Load profile history for a model (for sparkline)
  const loadProfileHistory = async (model) => {
    if (anomalyProfileHistory[model]) return;
    try {
      const data = await api.getModelProfileHistory(model, 30);
      setAnomalyProfileHistory(prev => ({ ...prev, [model]: data || [] }));
    } catch (e) { console.error(e); }
  };

  // --- Freshness: fields are model, last_run_at, hours_since_run, is_stale, row_count ---
  const filteredFreshness = useMemo(() => {
    let data = freshness;
    if (freshnessFilter) data = data.filter(m => (m.model || '').toLowerCase().includes(freshnessFilter.toLowerCase()));
    if (freshnessStatus === 'stale') data = data.filter(m => m.is_stale);
    if (freshnessStatus === 'fresh') data = data.filter(m => freshLabel(m) === 'FRESH');
    data = data.slice().sort((a, b) => {
      const sa = (a.model || '').split('.')[0];
      const sb = (b.model || '').split('.')[0];
      const w = schemaWeight(sa) - schemaWeight(sb);
      if (w !== 0) return w;
      return (a.model || '').localeCompare(b.model || '');
    });
    return sortData(data, freshSort.sortKey, freshSort.sortDir, (item, key) => {
      if (key === 'model') return item.model || '';
      if (key === 'hours_since_run') return item.hours_since_run ?? 9999;
      if (key === 'is_stale') return item.is_stale ? 1 : 0;
      if (key === 'row_count') return item.row_count ?? 0;
      return item[key];
    });
  }, [freshness, freshnessFilter, freshnessStatus, freshSort.sortKey, freshSort.sortDir]);

  // --- Profiles: fields are model, row_count, column_count, null_percentages (dict), distinct_counts (dict), profiled_at ---
  const filteredProfiles = useMemo(() => {
    let data = profiles;
    if (profileFilter) data = data.filter(p => (p.model || '').toLowerCase().includes(profileFilter.toLowerCase()));
    data = data.slice().sort((a, b) => {
      const sa = (a.model || '').split('.')[0];
      const sb = (b.model || '').split('.')[0];
      const w = schemaWeight(sa) - schemaWeight(sb);
      if (w !== 0) return w;
      return (a.model || '').localeCompare(b.model || '');
    });
    return sortData(data, profileSort.sortKey, profileSort.sortDir, (item, key) => {
      if (key === 'model') return item.model || '';
      if (key === 'row_count') return item.row_count ?? 0;
      if (key === 'column_count') return item.column_count ?? 0;
      return item[key];
    });
  }, [profiles, profileFilter, profileSort.sortKey, profileSort.sortDir]);

  // --- Assertions: fields are model, expression, passed (bool), detail, checked_at ---
  const filteredAssertions = useMemo(() => {
    let data = assertions;
    if (assertionFilter) data = data.filter(a => (a.model || '').toLowerCase().includes(assertionFilter.toLowerCase()) || (a.expression || '').toLowerCase().includes(assertionFilter.toLowerCase()));
    if (assertionStatus === 'pass') data = data.filter(a => a.passed === true);
    if (assertionStatus === 'fail') data = data.filter(a => a.passed === false);
    if (assertionStatus === 'not_run') data = data.filter(a => a.passed == null);
    data = data.slice().sort((a, b) => {
      const sa = (a.model || '').split('.')[0];
      const sb = (b.model || '').split('.')[0];
      const w = schemaWeight(sa) - schemaWeight(sb);
      if (w !== 0) return w;
      return (a.model || '').localeCompare(b.model || '');
    });
    return sortData(data, assertionSort.sortKey, assertionSort.sortDir, (item, key) => {
      if (key === 'model') return item.model || '';
      if (key === 'passed') return item.passed == null ? 1 : item.passed ? 0 : 2;
      if (key === 'checked_at') return item.checked_at || '';
      return item[key];
    });
  }, [assertions, assertionFilter, assertionStatus, assertionSort.sortKey, assertionSort.sortDir]);

  // Group assertions by model for the collapsible view
  const groupedAssertions = useMemo(() => {
    const groups = {};
    for (const a of filteredAssertions) {
      const model = a.model || 'unknown';
      if (!groups[model]) groups[model] = { model, assertions: [], passed: 0, failed: 0, waiting: 0, latest: null };
      groups[model].assertions.push(a);
      if (a.passed == null) groups[model].waiting++;
      else if (a.passed) groups[model].passed++;
      else groups[model].failed++;
      if (!groups[model].latest || (a.checked_at || '') > (groups[model].latest || '')) groups[model].latest = a.checked_at;
    }
    return Object.values(groups).sort((a, b) => {
      // Failed models first, then by schema weight
      if (a.failed > 0 && b.failed === 0) return -1;
      if (a.failed === 0 && b.failed > 0) return 1;
      const sa = (a.model || '').split('.')[0];
      const sb = (b.model || '').split('.')[0];
      const w = schemaWeight(sa) - schemaWeight(sb);
      if (w !== 0) return w;
      return (a.model || '').localeCompare(b.model || '');
    });
  }, [filteredAssertions]);

  // --- Merge contract definitions with latest history results ---
  // Each contract gets its latest run result (passed, detail, checked_at) attached
  const mergedContracts = useMemo(() => {
    // Build lookup: contract_name -> latest history entry
    const latestByName = {};
    for (const h of contractHistory) {
      const key = h.contract_name;
      if (!latestByName[key] || (h.checked_at || '') > (latestByName[key].checked_at || '')) {
        latestByName[key] = h;
      }
    }
    return contracts.map(c => {
      const latest = latestByName[c.name];
      return {
        ...c,
        passed: latest ? latest.passed : null,
        detail: latest ? latest.detail : null,
        checked_at: latest ? latest.checked_at : null,
        consecutive_failures: latest ? (latest.consecutive_failures || 0) : 0,
        _hasResult: !!latest,
      };
    });
  }, [contracts, contractHistory]);

  const filteredContracts = useMemo(() => {
    const source = showHistory ? contractHistory : mergedContracts;
    const activeSort = showHistory ? historySort : contractSort;
    let data = source;
    if (contractFilter) data = data.filter(c => (c.model || '').toLowerCase().includes(contractFilter.toLowerCase()) || (c.name || c.contract_name || '').toLowerCase().includes(contractFilter.toLowerCase()));
    if (contractStatus === 'pass') data = data.filter(c => c.passed === true);
    if (contractStatus === 'fail') data = data.filter(c => c.passed === false);
    if (contractStatus === 'not_run') data = data.filter(c => c.passed == null);
    return sortData(data, activeSort.sortKey, activeSort.sortDir, (item, key) => {
      if (key === 'model') return item.model || '';
      if (key === 'name') return item.name || item.contract_name || '';
      if (key === 'severity') return item.severity || '';
      if (key === 'passed') return item.passed == null ? 2 : item.passed ? 0 : 1;
      if (key === 'checked_at') return item.checked_at || '';
      return item[key];
    });
  }, [mergedContracts, contractHistory, showHistory, contractFilter, contractStatus, contractSort.sortKey, contractSort.sortDir, historySort.sortKey, historySort.sortDir]);

  // Build column detail rows for a profile's null_percentages + distinct_counts
  const profileColumns = (p) => {
    const nulls = p.null_percentages || {};
    const distincts = p.distinct_counts || {};
    const allCols = [...new Set([...Object.keys(nulls), ...Object.keys(distincts)])];
    return allCols.map(col => ({
      name: col,
      null_pct: nulls[col] ?? null,
      distinct: distincts[col] ?? null,
    }));
  };

  // Each list is read from its top.
  const scroller = useRef(null);
  useEffect(() => { if (scroller.current) scroller.current.scrollTop = 0; }, [tab]);

  return (
    <div style={s.container}>
      <div style={s.header}>
        <div className="havn-cards" style={s.cards}>
          <div style={s.card}>
            <div style={s.cardLabel}>Models</div>
            <div style={s.cardValue}>{!known || loadErrors.freshness !== undefined ? '–' : totalModels}</div>
          </div>
          <div style={{ ...s.card, ...(staleModels > 0 && loadErrors.freshness === undefined ? s.cardAlert : {}) }}>
            <div style={s.cardLabel}>Stale</div>
            <div style={{ ...s.cardValue, color: staleModels > 0 ? 'var(--havn-red)' : 'var(--havn-text-dim)' }}>{!known || loadErrors.freshness !== undefined ? '–' : staleModels}</div>
          </div>
          <div style={s.card}>
            <div style={s.cardLabel}>Assertions</div>
            <div style={{ ...s.cardValue, color: assertionRate == null ? 'var(--havn-text-dim)' : assertionRate === 100 ? 'var(--havn-green)' : assertionRate >= 80 ? 'var(--havn-yellow)' : 'var(--havn-red)' }}>
              {assertionRate != null ? `${assertionRate}%` : '–'}
            </div>
            {assertionRate != null && <div style={s.cardDetail}>{passedAssertions}/{assertions.length} passed{waitingAssertions ? `, ${waitingAssertions} not run` : ''}</div>}
          </div>
          <div style={s.card}>
            <div style={s.cardLabel}>Contracts</div>
            <div style={{ ...s.cardValue, color: contractRate == null ? 'var(--havn-text-dim)' : contractRate === 100 ? 'var(--havn-green)' : contractRate >= 80 ? 'var(--havn-yellow)' : 'var(--havn-red)' }}>
              {contractRate != null ? `${contractRate}%` : '–'}
            </div>
            {contractRate != null && <div style={s.cardDetail}>{passedContracts}/{contractHistory.length} passed</div>}
          </div>
          <div style={s.card}>
            <div style={s.cardLabel}>Anomalies</div>
            <div style={{ ...s.cardValue, color: anomalyCount > 0 ? 'var(--havn-yellow)' : 'var(--havn-text-dim)' }}>{!known || loadErrors.anomalies !== undefined ? '–' : anomalyCount}</div>
          </div>
        </div>
        <div className="havn-tabs" style={s.tabs} role="tablist" aria-label="Quality views">
          {SUB_TABS.filter(t => t !== 'Tidy up models' || can('write')).filter(t => t !== 'To go through' || t === tab || assertions.some(a => /^judged\(/.test(a.expression))).map(t => (
            <button key={t} type="button" role="tab" aria-selected={tab === t} style={{ ...s.tab, ...(tab === t ? s.tabActive : {}) }} onClick={() => setTab(t)}>{$t(t)}</button>
          ))}
        </div>
      </div>
      <div style={s.content} ref={scroller}>
        {/* It has its own reading, and goes on while the rest is read again after a build. */}
        {tab === 'Tidy up models' && <TidyPanel locale={$locale()} onBuilt={() => { onModelsChanged?.(); loadAll(); }} />}
        {tab === 'Tidy up models' ? null : loading ? <p style={{ color: 'var(--havn-text-secondary)' }}><Waiting label={`Loading ${awaited.join(", ") || "quality data"}`} /></p> : (
          <>
            {tabFailures.map(([what, message]) => (
              <LoadError key={what} what={what} error={message} onRetry={loadAll} style={{ marginBottom: 12 }} />
            ))}

            {tab === 'All checks' && (
              <AllChecks assertions={assertions} contracts={mergedContracts} watched={watched} anomalies={anomalies} freshness={freshness} onNavigate={onNavigate} onQuery={onQuery} onOpenFile={onOpenFile} styles={s}
                failures={[['fresh', loadErrors.freshness], ['assertion', loadErrors.assertions], ['contract', loadErrors.contracts ?? loadErrors.history], ['anomaly', loadErrors.anomalies]].filter(([, m]) => m !== undefined).map(([k]) => k)} />
            )}

            {/* ─── FRESHNESS ─── */}
            {tab === 'Freshness' && !tabFailed && (
              <>
                <div style={s.toolbar}>
                  <input style={s.filterInput} placeholder="Filter by model..." aria-label="Filter freshness by model" value={freshnessFilter} onChange={e => setFreshnessFilter(e.target.value)} />
                  <select style={s.filterSelect} value={freshnessStatus} aria-label="Filter by freshness status" onChange={e => setFreshnessStatus(e.target.value)}>
                    <option value="all">All</option>
                    <option value="stale">Stale Only</option>
                    <option value="fresh">Fresh Only</option>
                  </select>
                  <span style={s.count}>{filteredFreshness.length} of {freshness.length}</span>
                </div>
                <WideTable style={s.table}>
                  <thead><tr>
                    <SortTh label="Model" sortKey="model" current={freshSort.sortKey} dir={freshSort.sortDir} onToggle={freshSort.toggle} style={s.th} />
                    <SortTh label="Last Run" sortKey="last_run_at" current={freshSort.sortKey} dir={freshSort.sortDir} onToggle={freshSort.toggle} style={s.th} />
                    <SortTh label="Hours Ago" sortKey="hours_since_run" current={freshSort.sortKey} dir={freshSort.sortDir} onToggle={freshSort.toggle} style={s.th} />
                    <SortTh label="Rows" sortKey="row_count" current={freshSort.sortKey} dir={freshSort.sortDir} onToggle={freshSort.toggle} style={s.th} />
                    <SortTh label="Status" sortKey="is_stale" current={freshSort.sortKey} dir={freshSort.sortDir} onToggle={freshSort.toggle} style={s.th} />
                  </tr></thead>
                  <tbody>
                    {filteredFreshness.length === 0 ? <tr><td colSpan={5} style={s.emptyCell}><div style={s.emptyState}>
                      {freshness.length > 0 ? 'No models match the current filter.' : (<>
                        <div style={s.emptyTitle}>No freshness data yet</div>
                        <div style={s.emptyText}>Run <code style={s.emptyCode}>havn transform</code> to build models and track their freshness.</div>
                      </>)}
                    </div></td></tr> :
                    filteredFreshness.map((m, i) => (
                      <tr key={i}>
                        <td style={s.td}>{m.model}</td>
                        <td style={{ ...s.td, whiteSpace: 'nowrap' }}>{clockText(m.last_run_at) || '–'}</td>
                        <td style={s.td}>{m.hours_since_run != null ? m.hours_since_run.toFixed(1) : '–'}</td>
                        <td style={s.td}>{m.row_count != null ? m.row_count.toLocaleString() : '–'}</td>
                        <td style={s.td}><span style={freshLabel(m) === 'FRESH' || m.is_stale ? s.badge(!m.is_stale) : { fontSize: 12, color: 'var(--havn-text-secondary)' }}>{freshLabel(m)}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </WideTable>
              </>
            )}

            {/* ─── PROFILES ─── */}
            {tab === 'Profiles' && !tabFailed && (
              <>
                <div style={s.toolbar}>
                  <input style={s.filterInput} placeholder="Filter by model..." aria-label="Filter profiles by model" value={profileFilter} onChange={e => setProfileFilter(e.target.value)} />
                  <span style={s.count}>{filteredProfiles.length} of {profiles.length}</span>
                </div>
                <WideTable style={s.table}>
                  <thead><tr>
                    <SortTh label="Model" sortKey="model" current={profileSort.sortKey} dir={profileSort.sortDir} onToggle={profileSort.toggle} style={s.th} />
                    <SortTh label="Row Count" sortKey="row_count" current={profileSort.sortKey} dir={profileSort.sortDir} onToggle={profileSort.toggle} style={s.th} />
                    <SortTh label="Columns" sortKey="column_count" current={profileSort.sortKey} dir={profileSort.sortDir} onToggle={profileSort.toggle} style={s.th} />
                    <th style={s.th}>Profiled At</th>
                  </tr></thead>
                  <tbody>
                    {filteredProfiles.length === 0 ? <tr><td colSpan={4} style={s.emptyCell}><div style={s.emptyState}>
                      {profiles.length > 0 ? 'No profiles match the current filter.' : (<>
                        <div style={s.emptyTitle}>No profiles yet</div>
                        <div style={s.emptyText}>Profiles capture row counts, null percentages, and distinct counts for each model.</div>
                      </>)}
                    </div></td></tr> :
                    filteredProfiles.map((p, i) => {
                      const cols = profileColumns(p);
                      return (
                        <React.Fragment key={i}>
                          <tr>
                            <td style={s.td}>
                              {cols.length > 0 ? (
                                <button type="button" style={s.expander} aria-expanded={expandedProfile === i} onClick={() => setExpandedProfile(expandedProfile === i ? null : i)}>
                                  <span aria-hidden="true">{expandedProfile === i ? '\u25BE' : '\u25B8'}</span> {p.model}
                                </button>
                              ) : p.model}
                            </td>
                            <td style={s.td}>{p.row_count != null ? p.row_count.toLocaleString() : '–'}</td>
                            <td style={s.td}>{p.column_count || '–'}</td>
                            <td style={{ ...s.td, whiteSpace: 'nowrap' }}>{clockText(p.profiled_at) || '–'}</td>
                          </tr>
                          {expandedProfile === i && (
                            <tr>
                              <td colSpan={4} style={{ padding: 0 }}>
                                <div style={{ maxHeight: 300, overflowY: 'auto' }}>
                                  <WideTable style={{ ...s.table, margin: 0 }}>
                                    <tbody>
                                      {cols.map((col, ci) => (
                                        <tr key={`${i}-${ci}`} style={{ background: 'var(--havn-bg-tertiary)' }}>
                                          <td style={{ ...s.td, paddingLeft: 32, fontFamily: 'monospace', fontSize: 12 }}>{col.name}</td>
                                          <td style={s.td}>{col.null_pct != null ? `${col.null_pct.toFixed(1)}% null` : '–'}</td>
                                          <td style={s.td}>{col.distinct != null ? `${col.distinct.toLocaleString()} distinct` : '–'}</td>
                                          <td style={s.td}></td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </WideTable>
                                </div>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </WideTable>
              </>
            )}

            {/* ─── ASSERTIONS ─── */}
            {tab === 'Assertions' && !tabFailed && (
              <>
                <div style={s.toolbar}>
                  <input style={s.filterInput} placeholder="Filter by model or expression..." aria-label="Filter assertions by model or expression" value={assertionFilter} onChange={e => setAssertionFilter(e.target.value)} />
                  <select style={s.filterSelect} value={assertionStatus} aria-label="Filter by assertion status" onChange={e => setAssertionStatus(e.target.value)}>
                    <option value="all">All</option>
                    <option value="pass">Pass Only</option>
                    <option value="fail">Fail Only</option>
                    <option value="not_run">Not Run Only</option>
                  </select>
                  <span style={s.count}>{groupedAssertions.length} model{groupedAssertions.length !== 1 ? 's' : ''}, {filteredAssertions.length} assertion{filteredAssertions.length !== 1 ? 's' : ''}</span>
                </div>
                <WideTable style={s.table}>
                  <thead><tr>
                    <th style={s.th}>Model</th>
                    <th style={s.th}>Result</th>
                    <th style={s.th}>Assertions</th>
                    <th style={s.th}>Last Checked</th>
                  </tr></thead>
                  <tbody>
                    {groupedAssertions.length === 0 ? <tr><td colSpan={4} style={s.emptyCell}><div style={s.emptyState}>
                      {assertions.length > 0 ? 'No assertions match the current filter.' : (<>
                        <div style={s.emptyTitle}>No assertions defined</div>
                        <div style={s.emptyText}>Add <code style={s.emptyCode}>-- assert: row_count &gt; 0</code> comments to your SQL models, then run a transform.</div>
                      </>)}
                    </div></td></tr> :
                    groupedAssertions.map((g) => {
                      const isExpanded = expandedAssertionModel === g.model;
                      const allPassed = g.failed === 0 && g.waiting === 0;
                      return (
                        <React.Fragment key={g.model}>
                          <tr>
                            <td style={s.td}>
                              <button type="button" style={s.expander} aria-expanded={isExpanded} onClick={() => setExpandedAssertionModel(isExpanded ? null : g.model)}>
                                <span aria-hidden="true">{isExpanded ? '\u25BE' : '\u25B8'}</span> {g.model}
                              </button>
                            </td>
                            <td style={s.td}>
                              {allPassed || g.failed > 0 ? <span style={s.badge(allPassed)}>{allPassed ? 'PASS' : 'FAIL'}</span> : <span style={s.badgeWait}>NOT RUN</span>}
                            </td>
                            <td style={s.td}>
                              {allPassed ? (
                                <span style={{ fontSize: 12, color: 'var(--havn-green)' }}>{g.passed} of {g.passed} passed</span>
                              ) : g.failed > 0 ? (
                                <span style={{ fontSize: 12, color: 'var(--havn-red)' }}>{g.failed} of {g.assertions.length} failed{g.waiting > 0 ? `, ${g.waiting} not run` : ''}</span>
                              ) : (
                                <span style={{ fontSize: 12, color: 'var(--havn-yellow)' }}>{g.waiting} of {g.assertions.length} not run</span>
                              )}
                            </td>
                            <td style={s.td}>{clockText(g.latest) || '–'}</td>
                          </tr>
                          {isExpanded && (
                            <tr>
                              <td colSpan={4} style={{ padding: 0 }}>
                                <div style={{ maxHeight: 300, overflowY: 'auto', background: 'var(--havn-bg-tertiary)' }}>
                                  <WideTable style={{ ...s.table, margin: 0 }}>
                                    <tbody>
                                      {g.assertions.map((a, ai) => (
                                        <tr key={ai}>
                                          <td style={{ ...s.td, paddingLeft: 32, width: 60 }}>
                                            {a.passed == null ? <span style={s.badgeWait}>NOT RUN</span> : <span style={s.badge(a.passed)}>{a.passed ? 'PASS' : 'FAIL'}</span>}
                                          </td>
                                          <td style={{ ...s.td, fontFamily: 'var(--havn-font-mono)', fontSize: 12 }}>{a.expression}</td>
                                          <td style={{ ...s.td, fontSize: 12, color: a.passed === false ? 'var(--havn-red)' : 'var(--havn-text-dim)' }}>{(a.passed == null ? a.not_run : a.detail) || '–'}</td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </WideTable>
                                </div>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </WideTable>
              </>
            )}

            {tab === 'To go through' && (
              <JudgePanel locale={$locale()} model={judged} onChanged={() => api.getAssertions(10000).then(setAssertions, () => {})} />
            )}

            {/* ─── CONTRACTS ─── */}
            {tab === 'Contracts' && !tabFailed && (
              <>
                <div style={s.toolbar}>
                  {canRun && <button style={s.btnPrimary} onClick={handleRunContracts} disabled={runningContracts}>
                    {runningContracts ? 'Running...' : 'Run contracts'}
                  </button>}
                  <button style={s.btn} onClick={() => { setShowHistory(!showHistory); setExpandedContract(null); }}>
                    {showHistory ? 'Show current' : 'Show run history'}
                  </button>
                  <input style={s.filterInput} placeholder="Filter by model or name..." aria-label="Filter contracts by model or name" value={contractFilter} onChange={e => setContractFilter(e.target.value)} />
                  <select style={s.filterSelect} value={contractStatus} aria-label="Filter by contract status" onChange={e => setContractStatus(e.target.value)}>
                    <option value="all">All</option>
                    <option value="pass">Pass Only</option>
                    <option value="fail">Fail Only</option>
                    {!showHistory && <option value="not_run">Not Run</option>}
                  </select>
                  <span style={s.count}>{filteredContracts.length} of {(showHistory ? contractHistory : mergedContracts).length}</span>
                </div>
                {showHistory ? (
                  <WideTable style={s.table}>
                    <thead><tr>
                      <SortTh label="Contract" sortKey="name" current={historySort.sortKey} dir={historySort.sortDir} onToggle={historySort.toggle} style={s.th} />
                      <SortTh label="Model" sortKey="model" current={historySort.sortKey} dir={historySort.sortDir} onToggle={historySort.toggle} style={s.th} />
                      <SortTh label="Result" sortKey="passed" current={historySort.sortKey} dir={historySort.sortDir} onToggle={historySort.toggle} style={s.th} />
                      <SortTh label="Level" sortKey="severity" current={historySort.sortKey} dir={historySort.sortDir} onToggle={historySort.toggle} style={s.th} />
                      <th style={s.th}>Detail</th>
                      <SortTh label="Checked At" sortKey="checked_at" current={historySort.sortKey} dir={historySort.sortDir} onToggle={historySort.toggle} style={s.th} />
                    </tr></thead>
                    <tbody>
                      {filteredContracts.length === 0 ? (
                        <tr><td colSpan={6} style={s.emptyCell}><div style={s.emptyState}>
                          <div style={s.emptyTitle}>No contract runs yet</div>
                          <div style={s.emptyText}>{canRun ? "Run contracts to validate data quality rules against your models." : "Results show here when an editor has run the contracts."}</div>
                          {canRun && <button style={{ ...s.btnPrimary, marginTop: 12 }} onClick={handleRunContracts} disabled={runningContracts}>{runningContracts ? 'Running...' : 'Run contracts'}</button>}
                        </div></td></tr>
                      ) : filteredContracts.map((c, i) => {
                        const detail = (() => { try { return typeof c.detail === 'string' ? JSON.parse(c.detail) : (c.detail || []); } catch { return []; } })();
                        const hasDetail = detail.length > 0;
                        const failedRules = detail.filter(d => !d.passed);
                        const isExpanded = expandedContract === `h-${i}`;
                        return (
                          <React.Fragment key={i}>
                            <tr>
                              <td style={s.td}>
                                {hasDetail ? (
                                  <button type="button" style={s.expander} aria-expanded={isExpanded} onClick={() => setExpandedContract(isExpanded ? null : `h-${i}`)}>
                                    <span aria-hidden="true">{isExpanded ? '\u25BE' : '\u25B8'}</span> {c.contract_name}
                                  </button>
                                ) : c.contract_name}
                              </td>
                              <td style={s.td}>{c.model}</td>
                              <td style={s.td}>
                                {c.error && detail.length === 0 ? (
                                  <span style={{ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: 'color-mix(in srgb, var(--havn-yellow) 15%, transparent)', color: 'var(--havn-yellow)' }}>SKIP</span>
                                ) : (
                                  <span style={s.badge(c.passed)}>{c.passed ? 'PASS' : 'FAIL'}</span>
                                )}
                              </td>
                              <td style={s.td}>
                                <span style={s.severityBadge(c.severity)}>{c.severity === 'warn' ? 'warning' : 'must pass'}</span>
                              </td>
                              <td style={s.td}>
                                {c.error && detail.length === 0 ? (
                                  <span style={{ fontSize: 12, color: 'var(--havn-yellow)' }}>{c.error}</span>
                                ) : c.passed ? (
                                  <span style={{ fontSize: 12, color: 'var(--havn-text-dim)' }}>{detail.length} rule{detail.length !== 1 ? 's' : ''} passed</span>
                                ) : (
                                  <span style={{ fontSize: 12, color: 'var(--havn-red)' }}>
                                    {failedRules.length} of {detail.length} rule{detail.length !== 1 ? 's' : ''} failed
                                    {(c.consecutive_failures || 0) > 1 && (
                                      <span style={{ marginLeft: 6, padding: '1px 6px', borderRadius: 3, fontSize: 10, background: 'color-mix(in srgb, var(--havn-red) 20%, transparent)', color: 'var(--havn-red)' }}>
                                        Failed {c.consecutive_failures}x in a row
                                      </span>
                                    )}
                                  </span>
                                )}
                              </td>
                              <td style={{ ...s.td, whiteSpace: 'nowrap' }}>{clockText(c.checked_at) || '–'}</td>
                            </tr>
                            {isExpanded && hasDetail && (
                              <tr>
                                <td colSpan={6} style={{ padding: 0 }}>
                                  <div style={{ maxHeight: 300, overflowY: 'auto', background: 'var(--havn-bg-tertiary)' }}>
                                    <WideTable style={{ ...s.table, margin: 0 }}>
                                      <tbody>
                                        {detail.map((d, di) => (
                                          <tr key={di}>
                                            <td style={{ ...s.td, paddingLeft: 32, width: 24 }}>
                                              <span style={s.badge(d.passed)}>{d.passed ? 'PASS' : 'FAIL'}</span>
                                            </td>
                                            <td style={{ ...s.td, fontFamily: 'var(--havn-font-mono)', fontSize: 12 }}>{d.expression}</td>
                                            <td style={{ ...s.td, fontSize: 12, color: d.passed ? 'var(--havn-text-dim)' : 'var(--havn-red)' }}>{d.detail || '–'}</td>
                                          </tr>
                                        ))}
                                      </tbody>
                                    </WideTable>
                                  </div>
                                </td>
                              </tr>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </WideTable>
                ) : (
                  <WideTable style={s.table}>
                    <thead><tr>
                      <SortTh label="Contract" sortKey="name" current={contractSort.sortKey} dir={contractSort.sortDir} onToggle={contractSort.toggle} style={s.th} />
                      <SortTh label="Model" sortKey="model" current={contractSort.sortKey} dir={contractSort.sortDir} onToggle={contractSort.toggle} style={s.th} />
                      <SortTh label="Last Result" sortKey="passed" current={contractSort.sortKey} dir={contractSort.sortDir} onToggle={contractSort.toggle} style={s.th} />
                      <SortTh label="Level" sortKey="severity" current={contractSort.sortKey} dir={contractSort.sortDir} onToggle={contractSort.toggle} style={s.th} />
                      <th style={s.th}>Rules</th>
                    </tr></thead>
                    <tbody>
                      {filteredContracts.length === 0 ? (
                        <tr><td colSpan={5} style={s.emptyCell}><div style={s.emptyState}>
                          <div style={s.emptyTitle}>No contracts defined</div>
                          <div style={s.emptyText}>Add YAML files in <code style={s.emptyCode}>contracts/</code> to define data quality rules for your models.</div>
                        </div></td></tr>
                      ) : filteredContracts.map((c, i) => {
                        const rules = c.assertions || [];
                        const detail = (() => { try { return typeof c.detail === 'string' ? JSON.parse(c.detail) : (c.detail || []); } catch { return []; } })();
                        const hasDetail = detail.length > 0;
                        const isExpanded = expandedContract === `d-${i}`;
                        return (
                          <React.Fragment key={i}>
                            <tr>
                              <td style={s.td}>
                                <button type="button" style={s.expander} aria-expanded={isExpanded} onClick={() => setExpandedContract(isExpanded ? null : `d-${i}`)}>
                                  <span aria-hidden="true">{isExpanded ? '\u25BE' : '\u25B8'}</span> {c.name}
                                </button>
                                {c.description && <div style={{ fontSize: 11, color: 'var(--havn-text-dim)', marginTop: 2 }}>{c.description}</div>}
                              </td>
                              <td style={s.td}>{c.model}</td>
                              <td style={s.td}>
                                {c.passed == null ? (
                                  <span style={{ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text-dim)' }}>NOT RUN</span>
                                ) : (
                                  <span style={s.badge(c.passed)}>{c.passed ? 'PASS' : 'FAIL'}</span>
                                )}
                              </td>
                              <td style={s.td}>
                                <span style={s.severityBadge(c.severity)}>{c.severity === 'warn' ? 'warning' : 'must pass'}</span>
                              </td>
                              <td style={s.td}>
                                {c.passed == null ? (
                                  <span style={{ fontSize: 12, color: 'var(--havn-text-dim)' }}>{rules.length} rule{rules.length !== 1 ? 's' : ''}</span>
                                ) : c.passed ? (
                                  <span style={{ fontSize: 12, color: 'var(--havn-green)' }}>{detail.length} of {detail.length} passed</span>
                                ) : (
                                  <span style={{ fontSize: 12, color: 'var(--havn-red)' }}>
                                    {detail.filter(d => !d.passed).length} of {detail.length} failed
                                    {(c.consecutive_failures || 0) > 1 && (
                                      <span style={{ marginLeft: 6, padding: '1px 6px', borderRadius: 3, fontSize: 10, background: 'color-mix(in srgb, var(--havn-red) 20%, transparent)', color: 'var(--havn-red)' }}>
                                        Failed {c.consecutive_failures}x in a row
                                      </span>
                                    )}
                                  </span>
                                )}
                              </td>
                            </tr>
                            {isExpanded && (
                              <tr>
                                <td colSpan={5} style={{ padding: 0 }}>
                                  <div style={{ maxHeight: 300, overflowY: 'auto', background: 'var(--havn-bg-tertiary)' }}>
                                    <WideTable style={{ ...s.table, margin: 0 }}>
                                      <tbody>
                                        {hasDetail ? detail.map((d, di) => (
                                          <tr key={di}>
                                            <td style={{ ...s.td, paddingLeft: 32, width: 60 }}>
                                              <span style={s.badge(d.passed)}>{d.passed ? 'PASS' : 'FAIL'}</span>
                                            </td>
                                            <td style={{ ...s.td, fontFamily: 'var(--havn-font-mono)', fontSize: 12 }}>{d.expression}</td>
                                            <td style={{ ...s.td, fontSize: 12, color: d.passed ? 'var(--havn-text-dim)' : 'var(--havn-red)' }}>{d.detail || '–'}</td>
                                          </tr>
                                        )) : rules.map((rule, ri) => (
                                          <tr key={ri}>
                                            <td style={{ ...s.td, paddingLeft: 32, width: 60 }}>
                                              <span style={{ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: 'var(--havn-bg)', color: 'var(--havn-text-dim)', whiteSpace: 'nowrap' }}>{'–'}</span>
                                            </td>
                                            <td style={{ ...s.td, fontFamily: 'var(--havn-font-mono)', fontSize: 12 }} colSpan={2}>{rule}</td>
                                          </tr>
                                        ))}
                                        {(c.columns || []).map((col, ci) => (
                                          <tr key={`col-${ci}`}>
                                            <td style={{ ...s.td, paddingLeft: 32, width: 60 }}>
                                              <span style={{ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: 'var(--havn-bg)', color: 'var(--havn-text-dim)', whiteSpace: 'nowrap' }}>column</span>
                                            </td>
                                            <td style={{ ...s.td, fontFamily: 'var(--havn-font-mono)', fontSize: 12 }}>
                                              {col.name} {col.type}{col.nullable === false ? ' NOT NULL' : ''}
                                            </td>
                                            <td style={{ ...s.td, fontSize: 12, color: 'var(--havn-text-dim)' }}>{col.description || '–'}</td>
                                          </tr>
                                        ))}
                                        {(c.errors || []).map((err, ei) => (
                                          <tr key={`err-${ei}`}>
                                            <td style={{ ...s.td, paddingLeft: 32, width: 60 }}>
                                              <span style={s.badge(false)}>FAIL</span>
                                            </td>
                                            <td style={{ ...s.td, fontSize: 12, color: 'var(--havn-red)' }} colSpan={2}>{err}</td>
                                          </tr>
                                        ))}
                                      </tbody>
                                    </WideTable>
                                  </div>
                                </td>
                              </tr>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </WideTable>
                )}
              </>
            )}

            {/* --- ANOMALIES --- */}
            {tab === 'Anomalies' && !tabFailed && (
              <>
                <div style={s.toolbar}>
                  <input style={s.filterInput} placeholder="Filter by model or metric..." aria-label="Filter anomalies by model or metric" value={anomalyFilter} onChange={e => setAnomalyFilter(e.target.value)} />
                  <span style={s.count}>{filteredAnomalies.length} anomal{filteredAnomalies.length !== 1 ? 'ies' : 'y'}</span>
                </div>
                {filteredAnomalies.length === 0 ? (
                  <div style={s.emptyState}>
                    <div style={s.emptyTitle}>No anomalies detected</div>
                    <div style={s.emptyText}>Each build is compared with the ones before it, and a number that is far from the usual stands here.</div>
                  </div>
                ) : (
                  <WideTable style={s.table}>
                    <thead><tr>
                      <SortTh label="Model" sortKey="model" current={anomalySort.sortKey} dir={anomalySort.sortDir} onToggle={anomalySort.toggle} style={s.th} />
                      <SortTh label="Metric" sortKey="metric" current={anomalySort.sortKey} dir={anomalySort.sortDir} onToggle={anomalySort.toggle} style={s.th} />
                      <th style={s.th}>Current vs Expected</th>
                      <SortTh label="Z-Score" sortKey="z_score" current={anomalySort.sortKey} dir={anomalySort.sortDir} onToggle={anomalySort.toggle} style={s.th} />
                      <th style={s.th}>Direction</th>
                      <SortTh label="Detected" sortKey="detected_at" current={anomalySort.sortKey} dir={anomalySort.sortDir} onToggle={anomalySort.toggle} style={s.th} />
                      <SortTh label="Now" sortKey="settled_at" current={anomalySort.sortKey} dir={anomalySort.sortDir} onToggle={anomalySort.toggle} style={s.th} />
                    </tr></thead>
                    <tbody>
                      {filteredAnomalies.map((a, i) => {
                        const isExpanded = expandedAnomaly === i;
                        const histData = anomalyProfileHistory[a.model];
                        return (
                          <React.Fragment key={i}>
                            <tr>
                              <td style={s.td}>
                                <button type="button" style={s.expander} aria-expanded={isExpanded} onClick={() => { setExpandedAnomaly(isExpanded ? null : i); if (!isExpanded) loadProfileHistory(a.model); }}>
                                  <span aria-hidden="true">{isExpanded ? '\u25BE' : '\u25B8'}</span> {a.model}
                                </button>
                              </td>
                              <td style={s.td}>
                                <span style={{ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text-secondary)' }}>
                                  {a.metric === 'row_count' ? 'Row Count' : a.metric === 'null_percentage' ? 'Null %' : a.metric === 'distinct_count' ? 'Distinct Count' : a.metric.replace(/^sum\((.+)\)$/, 'Sum of $1').replace(/^avg\((.+)\)$/, 'Average of $1').replace(/^empty\((.+)\)$/, 'Empty cells in $1')}
                                </span>
                              </td>
                              <td style={s.td}>
                                <span style={{ fontFamily: 'var(--havn-font-mono)', fontSize: 12 }}>
                                  {short(a.current_value)} <span style={{ color: 'var(--havn-text-dim)' }}>vs {short(a.mean_value)} +/- {short(a.stddev_value)}</span>
                                </span>
                              </td>
                              <td style={s.td}>
                                <span style={{ fontWeight: 600, color: Math.abs(a.z_score) > 3 ? 'var(--havn-red)' : 'var(--havn-yellow)' }}>
                                  {a.z_score > 0 ? '+' : ''}{a.z_score?.toFixed(1)}
                                </span>
                              </td>
                              <td style={s.td}>
                                <span style={{ fontSize: 16, color: a.direction === 'increase' ? 'var(--havn-red)' : 'var(--havn-green)' }}>
                                  {a.direction === 'increase' ? '\u25B2' : '\u25BC'}
                                </span>
                              </td>
                              <td style={{ ...s.td, whiteSpace: 'nowrap' }}>{clockText(a.detected_at) || '–'}</td>
                              <td style={{ ...s.td, whiteSpace: 'nowrap', color: a.settled_at ? 'var(--havn-green)' : 'var(--havn-yellow)' }}>{a.settled_at ? `Back to normal ${clockText(a.settled_at)}` : 'Still unusual'}</td>
                            </tr>
                            {isExpanded && (
                              <tr>
                                <td colSpan={7} style={{ padding: '8px 12px', background: 'var(--havn-bg-tertiary)' }}>
                                  <div style={{ fontSize: 12, color: 'var(--havn-text-secondary)', marginBottom: 6 }}>{a.message}</div>
                                  {histData ? (
                                    <AnomalySparkline data={histData} metric={a.metric} currentValue={a.current_value} meanValue={a.mean_value} stddevValue={a.stddev_value} />
                                  ) : (
                                    <span style={{ fontSize: 12, color: 'var(--havn-text-dim)' }}><Waiting label="Loading history" /></span>
                                  )}
                                </td>
                              </tr>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </WideTable>
                )}
                <WatchedNumbers watched={watched} filter={anomalyFilter} />
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}

const _named = (columns) => columns.length ? <span style={{ fontFamily: 'var(--havn-font-mono)', fontSize: 12 }}>{columns.join(', ')}</span> : '–';

/** What the watch on strange numbers looks at, and what it does not. */
function WatchedNumbers({ watched, filter }) {
  if (!watched) return null;
  if (!watched.enabled) return <p style={s.emptyText}>The watch is off: <code style={s.emptyCode}>quality.anomaly_detection.enabled</code> in project.yml is false.</p>;
  const models = watched.models.filter(m => m.model.toLowerCase().includes(filter.toLowerCase()));
  return (
    <section aria-label="What is watched" style={{ marginTop: 24 }}>
      <h3 style={{ fontSize: 14, margin: '0 0 6px' }}>What is watched</h3>
      <p style={{ ...s.emptyText, maxWidth: 760, margin: '0 0 12px' }}>
        In every model: the row count, the share of empty cells and the number of distinct values, as an average of the columns. In number columns: the sum and the average too.
        A build is compared with the last {watched.lookback} builds, from the {watched.builds_needed}th build on, and told when it is more than {watched.threshold} standard deviations from the mean.
      </p>
      {models.length > 0 && (
        <WideTable style={s.table}>
          <thead><tr><th style={s.th}>Model</th><th style={s.th}>Builds</th><th style={s.th}>Sum and average watched</th><th style={s.th}>Number columns not summed</th></tr></thead>
          <tbody>
            {models.map(m => (
              <tr key={m.model}>
                <td style={s.td}>{m.model}</td>
                <td style={{ ...s.td, whiteSpace: 'nowrap' }}>{m.builds.toLocaleString()}{m.builds < watched.builds_needed && <span style={{ color: 'var(--havn-text-dim)' }}> of {watched.builds_needed} needed</span>}</td>
                <td style={s.td}>{_named(m.summed)}</td>
                <td style={s.td}>{_named(m.not_summed)}</td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
    </section>
  );
}

// Sparkline component: shows last N profile values as colored dots with the anomaly highlighted
function AnomalySparkline({ data, metric, currentValue, meanValue, stddevValue }) {
  if (!data || data.length === 0) return <span style={{ fontSize: 12, color: 'var(--havn-text-dim)' }}>No history</span>;

  // Extract the relevant metric values from profile history
  const values = data.map(d => {
    if (metric === 'row_count') return d.row_count ?? null;
    if (metric === 'null_percentage') {
      const pcts = d.null_percentages || {};
      const vals = Object.values(pcts);
      return vals.length > 0 ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
    }
    if (metric === 'distinct_count') {
      const cts = d.distinct_counts || {};
      const vals = Object.values(cts);
      return vals.length > 0 ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
    }
    const emptied = /^empty\((.+)\)$/.exec(metric);
    if (emptied) return d.null_percentages?.[emptied[1]] ?? null;
    const [, figure, column] = /^(sum|avg)\((.+)\)$/.exec(metric) || [];
    return d.number_totals?.[column]?.[figure] ?? null;
  }).filter(v => v != null);

  // Add current value at the end
  const allValues = [...values, currentValue];
  if (allValues.length === 0) return null;

  const max = Math.max(...allValues);
  const min = Math.min(...allValues);
  const range = max - min || 1;

  const dotSize = 6;
  const width = Math.min(allValues.length * 14, 400);
  const height = 40;
  const padY = 6;

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
      <svg width={width} height={height + padY * 2} style={{ display: 'block' }}>
        {/* Mean line */}
        {meanValue != null && (
          <line
            x1={0} x2={width}
            y1={padY + (1 - (meanValue - min) / range) * height}
            y2={padY + (1 - (meanValue - min) / range) * height}
            stroke="var(--havn-text-dim)" strokeDasharray="3,3" strokeWidth={1} opacity={0.5}
          />
        )}
        {/* Stddev band */}
        {meanValue != null && stddevValue != null && (
          <rect
            x={0} width={width}
            y={padY + (1 - Math.min((meanValue + stddevValue - min) / range, 1)) * height}
            height={Math.max((2 * stddevValue / range) * height, 2)}
            fill="var(--havn-accent)" opacity={0.08} rx={2}
          />
        )}
        {/* Dots and connecting line */}
        {allValues.map((v, idx) => {
          const x = allValues.length === 1 ? width / 2 : (idx / (allValues.length - 1)) * (width - dotSize) + dotSize / 2;
          const y = padY + (1 - (v - min) / range) * height;
          const isLast = idx === allValues.length - 1;
          const color = isLast ? 'var(--havn-red)' : 'var(--havn-accent)';
          const r = isLast ? dotSize / 2 + 1 : dotSize / 2;

          // Line to next dot
          let line = null;
          if (idx < allValues.length - 1) {
            const nx = ((idx + 1) / (allValues.length - 1)) * (width - dotSize) + dotSize / 2;
            const ny = padY + (1 - (allValues[idx + 1] - min) / range) * height;
            line = <line x1={x} y1={y} x2={nx} y2={ny} stroke="var(--havn-accent)" strokeWidth={1} opacity={0.3} />;
          }

          return (
            <React.Fragment key={idx}>
              {line}
              <circle cx={x} cy={y} r={r} fill={color} opacity={isLast ? 1 : 0.6} />
            </React.Fragment>
          );
        })}
      </svg>
      <div style={{ fontSize: 11, color: 'var(--havn-text-dim)', lineHeight: 1.4 }}>
        <div>{allValues.length} data points</div>
        <div style={{ color: 'var(--havn-red)' }}>Current: {short(currentValue)}</div>
        <div>Mean: {short(meanValue)}</div>
      </div>
    </div>
  );
}

const s = {
  container: { height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--havn-bg)' },
  header: { display: 'flex', flexDirection: 'column', padding: '8px 12px', borderBottom: '1px solid var(--havn-border)' },
  cards: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(104px, 1fr))', gap: 10, marginBottom: 16 },
  card: { background: 'var(--havn-bg-secondary)', border: '1px solid var(--havn-border)', borderRadius: 8, padding: '10px 14px' },
  cardAlert: { border: '1px solid color-mix(in srgb, var(--havn-red) 40%, var(--havn-border))' },
  cardLabel: { fontSize: 10, color: 'var(--havn-text-dim)', textTransform: 'uppercase', letterSpacing: '0.5px', fontWeight: 600, marginBottom: 2 },
  cardValue: { fontSize: 22, fontWeight: 700, color: 'var(--havn-text)', lineHeight: 1.2 },
  cardDetail: { fontSize: 11, color: 'var(--havn-text-dim)', marginTop: 2 },
  tabs: { display: 'flex', gap: 0 },
  tab: { padding: '8px 20px', cursor: 'pointer', font: 'inherit', fontSize: 13, color: 'var(--havn-text-secondary)', background: 'none', border: 'none', borderBottom: '2px solid transparent' },
  tabActive: { color: 'var(--havn-text)', borderBottom: '2px solid var(--havn-accent)' },
  content: { flex: 1, overflow: 'auto', padding: 20 },
  // Row expanders and sort headers are buttons styled to look like the text
  // they replaced, so they can be reached and used from the keyboard.
  expander: { background: 'none', border: 'none', padding: 0, font: 'inherit', color: 'var(--havn-accent)', cursor: 'pointer', textAlign: 'left' },
  sortBtn: { background: 'none', border: 'none', padding: 0, font: 'inherit', color: 'inherit', cursor: 'pointer', textAlign: 'left', textTransform: 'inherit', letterSpacing: 'inherit', userSelect: 'none' },
  toolbar: { display: 'flex', gap: 8, marginBottom: 12, alignItems: 'center', flexWrap: 'wrap' },
  filterInput: { padding: '5px 10px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 6, fontSize: 12, width: 220 },
  filterSelect: { padding: '5px 8px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 6, fontSize: 12 },
  count: { fontSize: 12, color: 'var(--havn-text-dim)', marginLeft: 'auto' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  // Sticky so the column labels stay put while the rows scroll. `content` is
  // the scroller and has 20px padding, which a sticky box sits inside of, so
  // top: -20 pins the header to the scroller's visible top edge instead of
  // leaving a 20px strip where rows show through above it.
  th: { textAlign: 'left', padding: '8px 12px', borderBottom: '1px solid var(--havn-border-light)', color: 'var(--havn-text-secondary)', fontSize: 11, textTransform: 'uppercase', letterSpacing: '0.3px', position: 'sticky', top: -20, zIndex: 1, background: 'var(--havn-bg)' },
  td: { padding: '8px 12px', borderBottom: '1px solid var(--havn-border)', color: 'var(--havn-text)' },
  badgeWait: { padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, whiteSpace: 'nowrap', background: 'color-mix(in srgb, var(--havn-yellow) 15%, transparent)', color: 'var(--havn-yellow)' },
  badge: (ok) => ({ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: ok ? 'color-mix(in srgb, var(--havn-green) 15%, transparent)' : 'color-mix(in srgb, var(--havn-red) 15%, transparent)', color: ok ? 'var(--havn-green)' : 'var(--havn-red)' }),
  severityBadge: () => ({ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 500, background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text-secondary)' }),
  btn: { padding: '4px 12px', background: 'var(--havn-btn-bg)', color: 'var(--havn-text)', border: '1px solid var(--havn-btn-border)', borderRadius: 'var(--havn-radius-lg)', cursor: 'pointer', fontSize: 11, fontWeight: 500 },
  btnPrimary: { padding: '4px 12px', background: 'var(--havn-green)', color: 'var(--havn-on-green)', border: '1px solid var(--havn-green-border)', borderRadius: 'var(--havn-radius-lg)', cursor: 'pointer', fontSize: 11, fontWeight: 500 },
  emptyCell: { padding: 0, borderBottom: '1px solid var(--havn-border)' },
  emptyState: { padding: '40px 20px', color: 'var(--havn-text-dim)', textAlign: 'center', fontSize: 13, lineHeight: 1.6 },
  emptyTitle: { fontSize: 14, fontWeight: 600, color: 'var(--havn-text-secondary)', marginBottom: 6 },
  emptyText: { fontSize: 12, color: 'var(--havn-text-dim)', lineHeight: 1.6, maxWidth: 380, margin: '0 auto' },
  emptyCode: { fontSize: 11, fontFamily: 'var(--havn-font-mono)', background: 'var(--havn-bg-tertiary)', padding: '1px 5px', borderRadius: 3 },
};
