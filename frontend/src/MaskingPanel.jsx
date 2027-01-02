import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import Waiting from "./Waiting";
import { api } from './api';
import { useAuth } from './AuthContext';
import { together } from './parts';
import { schemaCompare } from './schemaOrder';
import { sortData, useSortable } from './sorting';
import WideTable from './WideTable';
import { clockText } from "./timeAgo";
import Name from "./Name";
import { $t } from "./words";

const ROLES = ['admin', 'editor', 'viewer'];

const CATEGORY_COLORS = {
  general: { bg: 'color-mix(in srgb, var(--havn-text-secondary) 15%, transparent)', color: 'var(--havn-text-secondary)' },
  pii: { bg: 'color-mix(in srgb, var(--havn-accent) 15%, transparent)', color: 'var(--havn-accent)' },
  financial: { bg: 'color-mix(in srgb, var(--havn-yellow) 15%, transparent)', color: 'var(--havn-yellow)' },
  analytics: { bg: 'color-mix(in srgb, var(--havn-purple) 15%, transparent)', color: 'var(--havn-purple)' },
};

const CATEGORY_ORDER = ['general', 'pii', 'financial', 'analytics'];
const CATEGORY_LABELS = { general: 'General', pii: 'PII', financial: 'Financial', analytics: 'Analytics' };

function emptyPolicy(authEnabled) {
  // When auth is disabled the local user is auto-admin, so the legacy default
  // of exempted_roles=['admin'] makes new policies silently inert for the
  // only user who exists. Default to no exemption in no-auth mode so the
  // policy actually masks for the caller.
  return {
    schema_name: '', table_name: '', column_name: '', method: 'redact',
    method_config: {}, condition_column: '', condition_value: '',
    exempted_roles: authEnabled ? ['admin'] : [], exempted_users: [],
  };
}

// A value with few possibilities is found by trying them all: a hash of a salary, or of a birth number, hides little.
const CODES = ['hash', 'consistent_hash'];
const A_NUMBER = /INT|DOUBLE|FLOAT|REAL|DECIMAL|NUMERIC|DATE|BOOL/i;
const NAMED_NUMBER = /ssn|fnr|f(ø|o|oe)dsel|personn|birth|orgnr|org_?n|phone|mobil|telefon|salary|l(ø|o|oe)nn|pin\b/i;
export function guessable(method, column) {
  return CODES.includes(method) && Boolean(column) && (A_NUMBER.test(column.type || '') || NAMED_NUMBER.test(column.name));
}

/** What a policy does beyond its own column: where it was set, where else it hides, and who still sees it. One line, and the rest for who opens it. */
function Beyond({ policy, onChange }) {
  const covers = policy.covers || [];
  const closed = policy.closed || [];
  const simple = policy.origin === 'simple_view';
  const open = policy.people_see;
  const roles = (policy.exempted_roles || []).join(', ');
  const said = [
    simple && 'Set in the simple view',
    covers.length > 0 && (covers.length === 1 ? 'hides 1 more column' : `hides ${covers.length} more columns`),
    closed.length > 0 && (closed.length === 1 ? 'closes 1 table' : `closes ${closed.length} tables`),
  ].filter(Boolean);
  if (!said.length) return null;
  return (
    <details className="havn-fold" style={s.reach}>
      <summary>{said.map((text, i) => <React.Fragment key={text}>{i > 0 && ', '}<span>{text}</span></React.Fragment>)}</summary>
      {simple && (
        <div>
          {open
            ? 'Hidden from the language model. People see it on the pages of the simple view: dashboards, answers and reports there. '
            : 'Hidden from the language model, and from everybody on the pages of the simple view. '}
          {roles ? <>Everywhere else only {roles} can see it.</> : 'Nobody can see it anywhere else.'}
        </div>
      )}
      {covers.length > 0 && <div style={{ marginTop: 4 }}>Also hides: {covers.map((c, i) => <React.Fragment key={c}>{i > 0 && ', '}<Name>{c}</Name></React.Fragment>)}</div>}
      {closed.length > 0 && <div style={{ marginTop: 4 }}>Closed to those it hides from, since their columns could not be traced: {closed.join(', ')}</div>}
      {simple && onChange && (
        <button type="button" style={{ ...s.actionBtn, marginTop: 6 }} onClick={() => onChange(policy, !open)}>
          {open ? 'Hide it from people there too' : 'Show it to people there'}
        </button>
      )}
    </details>
  );
}

function configText(config) {
  const parts = [];
  for (const [key, val] of Object.entries(config || {})) {
    if (key === 'people' || val === '' || val === null || val === undefined) continue;
    const label = key.replace(/_/g, ' ');
    parts.push(`${label}: ${val}`);
  }
  return parts.join(', ');
}

function SortTh({ label, sortKey, current, dir, onToggle, style }) {
  const active = current === sortKey;
  const arrow = active ? (dir === 'asc' ? ' \u25B4' : ' \u25BE') : '';
  // A real button, so sorting works from the keyboard; aria-sort on the
  // header says which way the column is sorted.
  return (
    <th style={style} aria-sort={active ? (dir === 'asc' ? 'ascending' : 'descending') : undefined}>
      <button type="button" style={s.sortBtn} onClick={() => onToggle(sortKey)}>
        {label}<span aria-hidden="true">{arrow}</span>
      </button>
    </th>
  );
}

function MethodBadge({ method, methods }) {
  const info = methods.find(m => m.id === method);
  const category = info?.category || 'general';
  const colors = CATEGORY_COLORS[category] || CATEGORY_COLORS.general;
  return (
    <span style={{ padding: '2px 8px', whiteSpace: 'nowrap', borderRadius: 4, fontSize: 11, fontWeight: 500, background: colors.bg, color: colors.color }}>
      {info?.name || method}
    </span>
  );
}

function RoleBadge({ role }) {
  return (
    <span style={{ padding: '1px 6px', borderRadius: 3, fontSize: 10, fontWeight: 500, background: 'color-mix(in srgb, var(--havn-accent) 12%, transparent)', color: 'var(--havn-accent)', marginRight: 4 }}>
      {role}
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Inline form row (replaces modal)                                    */
/* ------------------------------------------------------------------ */

/** Ticks for the roles, and for each person who is not left out by role already. */
function WhoSees({ roles, people, users, onRole, onPerson }) {
  const others = users.filter(u => !roles.includes(u.role) || people.includes(u.username));
  const gone = people.filter(name => !users.some(u => u.username === name));
  return (
    <div style={{ display: 'flex', gap: '4px 12px', paddingTop: 4, flexWrap: 'wrap' }}>
      {ROLES.map(role => (
        <label key={role} style={s.checkLabel}>
          <input type="checkbox" checked={roles.includes(role)} onChange={() => onRole(role)} />
          <span>{role}</span>
        </label>
      ))}
      {[...others.map(u => u.username), ...gone].map(name => (
        <label key={`@${name}`} style={s.checkLabel} title={gone.includes(name) ? 'There is no account with this name' : undefined}>
          <input type="checkbox" checked={people.includes(name)} onChange={() => onPerson(name)} />
          <Name>{name}</Name>
        </label>
      ))}
    </div>
  );
}

const flipped = (list, value) => (list.includes(value) ? list.filter(v => v !== value) : [...list, value]);

function PolicyFormRow({ initial, methods, users, onSave, onCancel, saving, colSpan }) {
  const [form, setForm] = useState(initial);
  const [showCondition, setShowCondition] = useState(!!(initial.condition_column));
  const isEdit = !!(initial.id);
  const formRef = useRef(null);
  const firstFieldRef = useRef(null);
  const conditionId = `masking-condition-${initial.id || 'new'}`;

  // The form opens at the top of the table (new) or in place of a row (edit),
  // which may be scrolled out of view, and the button that opened it is gone
  // or disabled. Bring the form into view and start the keyboard in it.
  useEffect(() => {
    formRef.current?.scrollIntoView?.({ block: 'nearest' });
    firstFieldRef.current?.focus({ preventScroll: true });
  }, []);

  // Cascading dropdowns: schemas -> tables -> columns
  const [schemas, setSchemas] = useState([]);
  const [tablesForSchema, setTablesForSchema] = useState([]);
  const [columnsForTable, setColumnsForTable] = useState([]);

  // Each lookup is dropped when the selection above it changes, so a slow
  // response for an earlier schema or table cannot replace the current one.
  useEffect(() => {
    let cancelled = false;
    api.listTables().then(tables => {
      if (cancelled) return;
      const unique = [...new Set(tables.map(t => t.schema))].filter(s => s !== '_havn' && s !== 'information_schema').sort(schemaCompare);
      setSchemas(unique);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!form.schema_name) { setTablesForSchema([]); setColumnsForTable([]); return; }
    let cancelled = false;
    api.listTables(form.schema_name).then(tables => {
      if (!cancelled) setTablesForSchema(tables.filter(t => t.schema === form.schema_name).map(t => t.name).sort());
    }).catch(() => { if (!cancelled) setTablesForSchema([]); });
    if (!isEdit) setColumnsForTable([]);
    return () => { cancelled = true; };
  }, [form.schema_name, isEdit]);

  useEffect(() => {
    if (!form.schema_name || !form.table_name) { setColumnsForTable([]); return; }
    let cancelled = false;
    api.describeTable(form.schema_name, form.table_name).then(desc => {
      if (!cancelled) setColumnsForTable([...(desc.columns || [])].sort((a, b) => (a.name < b.name ? -1 : 1)));
    }).catch(() => { if (!cancelled) setColumnsForTable([]); });
    return () => { cancelled = true; };
  }, [form.schema_name, form.table_name]);

  const updateForm = useCallback((key, value) => setForm(f => ({ ...f, [key]: value })), []);

  const toggleRole = useCallback((role) => {
    setForm(f => ({ ...f, exempted_roles: flipped(f.exempted_roles, role) }));
  }, []);

  const selectedMethod = useMemo(() => methods.find(m => m.id === form.method), [methods, form.method]);

  const handleMethodChange = useCallback((methodId) => {
    const newMethod = methods.find(m => m.id === methodId);
    const newConfig = {};
    if (newMethod?.config) {
      for (const field of newMethod.config) {
        newConfig[field.key] = field.default ?? '';
      }
    }
    setForm(f => ({ ...f, method: methodId, method_config: newConfig }));
  }, [methods]);

  const updateConfig = useCallback((key, value, type) => {
    setForm(f => ({
      ...f,
      method_config: {
        ...f.method_config,
        [key]: type === 'int' ? (parseInt(value) || 0) : type === 'float' ? (parseFloat(value) || 0) : value,
      }
    }));
  }, []);

  const grouped = useMemo(() => {
    const groups = {};
    for (const cat of CATEGORY_ORDER) groups[cat] = [];
    for (const m of methods) {
      const cat = m.category || 'general';
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(m);
    }
    return groups;
  }, [methods]);

  const handleSubmit = useCallback(() => {
    const payload = { ...form };
    delete payload.id;
    if (!selectedMethod?.config?.length) delete payload.method_config;
    else {
      const cleaned = {};
      for (const [k, v] of Object.entries(payload.method_config || {})) {
        if (v !== '' && v !== null && v !== undefined) cleaned[k] = v;
      }
      payload.method_config = Object.keys(cleaned).length > 0 ? cleaned : undefined;
      if (!payload.method_config) delete payload.method_config;
    }
    if (!payload.condition_column) { delete payload.condition_column; delete payload.condition_value; }
    onSave(payload);
  }, [form, selectedMethod, onSave]);

  const canSave = form.schema_name && form.table_name && form.column_name && !saving;

  return (
    <tr>
      <td colSpan={colSpan} style={{ padding: 0, borderBottom: '1px solid var(--havn-border)' }}>
        <div style={s.formRow} ref={formRef}>
          <div style={s.formRowHeader}>
            <span style={s.formRowTitle}>{isEdit ? 'Edit Policy' : 'New Policy'}</span>
          </div>
          <div style={s.formRowBody}>
            {/* Target row */}
            <div style={s.formFieldRow}>
              <div style={s.formField}>
                <label style={s.label}>Schema</label>
                <select ref={firstFieldRef} aria-label="Schema" style={s.select} value={form.schema_name} onChange={e => { updateForm('schema_name', e.target.value); updateForm('table_name', ''); updateForm('column_name', ''); }}>
                  <option value="">Select...</option>
                  {schemas.map(sc => <option key={sc} value={sc}>{sc}</option>)}
                </select>
              </div>
              <div style={s.formField}>
                <label style={s.label}>Table</label>
                <select aria-label="Table" style={s.select} value={form.table_name} onChange={e => { updateForm('table_name', e.target.value); updateForm('column_name', ''); }} disabled={!form.schema_name}>
                  <option value="">Select...</option>
                  {tablesForSchema.map(t => <option key={t} value={t}>{t}</option>)}
                </select>
              </div>
              <div style={s.formField}>
                <label style={s.label}>Column</label>
                <select aria-label="Column" style={s.select} value={form.column_name} onChange={e => updateForm('column_name', e.target.value)} disabled={!form.table_name}>
                  <option value="">Select...</option>
                  {columnsForTable.map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
                </select>
              </div>
              <div style={{ ...s.formField, flex: 1.5 }}>
                <label style={s.label}>Masking Method</label>
                <select aria-label="Masking method" style={s.select} value={form.method} onChange={e => handleMethodChange(e.target.value)}>
                  {CATEGORY_ORDER.map(cat => (
                    grouped[cat]?.length > 0 && (
                      <optgroup key={cat} label={CATEGORY_LABELS[cat]}>
                        {grouped[cat].map(m => (
                          <option key={m.id} value={m.id}>{m.name}</option>
                        ))}
                      </optgroup>
                    )
                  ))}
                </select>
              </div>
            </div>

            {/* Method info */}
            {selectedMethod && (
              <div style={s.methodInfo}>
                <span style={s.methodDescription}>{selectedMethod.description}</span>
                {selectedMethod.example && (
                  <span style={{ marginLeft: 12 }}>
                    <code style={s.exampleCode}>{selectedMethod.example.input}</code>
                    <span style={s.exampleArrow}>{' \u2192 '}</span>
                    <code style={s.exampleCode}>{selectedMethod.example.output}</code>
                  </span>
                )}
              </div>
            )}

            {guessable(form.method, columnsForTable.find(c => c.name === form.column_name)) && (
              <div role="status" style={s.warning}>
                {form.column_name} has few possible values. Anyone can hash them all and read this column back. Full Redact or Nullify hides it for good.
              </div>
            )}

            {/* Config fields + roles on one row */}
            <div className="havn-stack" style={s.formFieldRow}>
              {selectedMethod?.config?.length > 0 && selectedMethod.config.map(field => (
                <div key={field.key} style={s.formField}>
                  <label style={s.label}>{field.label}</label>
                  <input
                    style={s.input}
                    type={field.type === 'int' || field.type === 'float' ? 'number' : 'text'}
                    step={field.type === 'float' ? '0.1' : undefined}
                    value={form.method_config[field.key] ?? field.default ?? ''}
                    onChange={e => updateConfig(field.key, e.target.value, field.type)}
                    placeholder={field.default != null ? String(field.default) : ''}
                  />
                </div>
              ))}
              <div style={s.formField}>
                <span style={s.label}>Exempt, sees the real values</span>
                <WhoSees roles={form.exempted_roles} people={form.exempted_users} users={users} onRole={toggleRole}
                         onPerson={(name) => setForm(f => ({ ...f, exempted_users: flipped(f.exempted_users, name) }))} />
              </div>
              <div style={s.formField}>
                <button
                  type="button"
                  style={{ ...s.sortBtn, ...s.label, cursor: 'pointer', userSelect: 'none' }}
                  onClick={() => setShowCondition(v => !v)}
                  aria-expanded={showCondition}
                  aria-controls={showCondition ? conditionId : undefined}
                >
                  <span aria-hidden="true">{showCondition ? '\u25BE' : '\u25B8'}</span> Condition
                </button>
                {showCondition && (
                  <div id={conditionId} style={{ display: 'flex', gap: 6 }}>
                    <input style={{ ...s.input, flex: 1 }} value={form.condition_column} onChange={e => updateForm('condition_column', e.target.value)} placeholder="column" aria-label="Condition column" />
                    <input style={{ ...s.input, flex: 1 }} value={form.condition_value} onChange={e => updateForm('condition_value', e.target.value)} placeholder="value" aria-label="Condition value" />
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Actions */}
          <div style={s.formRowActions}>
            <button style={s.btnCancel} onClick={onCancel}>Cancel</button>
            <button style={s.btnPrimary} onClick={handleSubmit} disabled={!canSave}>
              {saving ? 'Saving...' : isEdit ? 'Save' : 'Create'}
            </button>
          </div>
        </div>
      </td>
    </tr>
  );
}


/* ------------------------------------------------------------------ */
/* Main Panel                                                          */
/* ------------------------------------------------------------------ */

export default function MaskingPanel({ showConfirm }) {
  const { authEnabled, currentUser } = useAuth();
  // Policies are a security control: only admins may change them (the API
  // answers 403 to anyone else), so the controls are not offered.
  // With auth off the local user is an admin, so this covers both modes.
  const canManage = currentUser?.role === 'admin';
  const [policies, setPolicies] = useState([]);
  const [methods, setMethods] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);

  // Inline form state: null | 'new' | policy id (for edit)
  const [formMode, setFormMode] = useState(null);

  // The policies ticked, to change who is exempt from all of them in one go.
  const [ticked, setTicked] = useState([]);
  const [exempt, setExempt] = useState({ roles: ['admin'], people: [] });
  const [users, setUsers] = useState([]);
  useEffect(() => {
    if (authEnabled && canManage) together.listUsers?.().then(found => setUsers(found || [])).catch(() => {});
  }, [authEnabled, canManage]);
  const saveExempt = async () => {
    setSaving(true);
    setError(null);
    try {
      for (const id of ticked) await api.updateMaskingPolicy(id, { exempted_roles: exempt.roles, exempted_users: exempt.people });
      setTicked([]);
    } catch (e) {
      setError(e.message || 'Save failed');
    }
    setSaving(false);
    await loadPolicies();
  };

  // Filters
  const [search, setSearch] = useState('');
  const [filterSchema, setFilterSchema] = useState('all');
  const [filterMethod, setFilterMethod] = useState('all');

  // Sort
  const sort = useSortable('schema_name');

  useEffect(() => {
    api.getMaskingMethods().then(setMethods).catch(() => {});
  }, []);

  // What failed to load leaves an empty list, which must not read as "there are none".
  const [unread, setUnread] = useState(false);
  const loadPolicies = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.listMaskingPolicies();
      setPolicies(data || []);
      setUnread(false);
    } catch (e) {
      setUnread(true);
      setError(e.message || 'Failed to load policies');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadPolicies(); }, [loadPolicies]);

  const schemas = useMemo(() => {
    const set = new Set(policies.map(p => p.schema_name).filter(Boolean));
    return [...set].sort(schemaCompare);
  }, [policies]);

  const methodIds = useMemo(() => {
    const set = new Set(policies.map(p => p.method).filter(Boolean));
    return [...set].sort();
  }, [policies]);

  const filteredPolicies = useMemo(() => {
    let data = policies;
    if (search) {
      const q = search.toLowerCase();
      data = data.filter(p =>
        (p.schema_name || '').toLowerCase().includes(q) ||
        (p.table_name || '').toLowerCase().includes(q) ||
        (p.column_name || '').toLowerCase().includes(q) ||
        (p.method || '').toLowerCase().includes(q)
      );
    }
    if (filterSchema !== 'all') data = data.filter(p => p.schema_name === filterSchema);
    if (filterMethod !== 'all') data = data.filter(p => p.method === filterMethod);
    return sortData(data, sort.sortKey, sort.sortDir, (item, key) => {
      if (key === 'target') return `${item.schema_name}.${item.table_name}`;
      if (key === 'column_name') return item.column_name || '';
      if (key === 'method') return item.method || '';
      if (key === 'created_at') return item.created_at || '';
      return item[key];
    });
  }, [policies, search, filterSchema, filterMethod, sort.sortKey, sort.sortDir]);

  const handleOpenNew = useCallback(() => setFormMode('new'), []);

  const handleEdit = useCallback((policy) => setFormMode(policy.id), []);

  const handleCloseForm = useCallback(() => setFormMode(null), []);

  const handleSave = useCallback(async (payload) => {
    setSaving(true);
    setError(null);
    try {
      if (formMode === 'new') {
        await api.createMaskingPolicy(payload);
      } else {
        await api.updateMaskingPolicy(formMode, payload);
      }
      setFormMode(null);
      await loadPolicies();
    } catch (e) {
      setError(e.message || 'Save failed');
    } finally {
      setSaving(false);
    }
  }, [formMode, loadPolicies]);

  const handleDelete = useCallback(async ({ id, schema_name, table_name, column_name }) => {
    if (showConfirm) {
      const ok = await showConfirm(`Delete the policy on ${schema_name}.${table_name}.${column_name}?`, `Everybody who can read ${schema_name}.${table_name} will see the values of ${column_name}. This cannot be undone.`, "Delete", true);
      if (!ok) return;
    }
    try {
      await api.deleteMaskingPolicy(id);
      await loadPolicies();
    } catch (e) {
      setError(e.message || 'Delete failed');
    }
  }, [loadPolicies, showConfirm]);

  const handlePeople = useCallback(async (policy, people_see) => {
    setError(null);
    try {
      await api.updateMaskingPolicy(policy.id, { people_see });
      await loadPolicies();
    } catch (e) {
      setError(e.message || 'Save failed');
    }
  }, [loadPolicies]);

  // Build initial form data for the inline form
  const formInitial = useMemo(() => {
    if (formMode === 'new') return emptyPolicy(authEnabled);
    if (formMode != null) {
      const p = policies.find(pol => pol.id === formMode);
      if (p) return {
        id: p.id,
        schema_name: p.schema_name || '',
        table_name: p.table_name || '',
        column_name: p.column_name || '',
        method: p.method || 'hash',
        method_config: p.method_config || {},
        condition_column: p.condition_column || '',
        condition_value: p.condition_value || '',
        exempted_roles: p.exempted_roles || ['admin'],
        exempted_users: p.exempted_users || [],
      };
    }
    return emptyPolicy(authEnabled);
  }, [formMode, policies, authEnabled]);

  const COL_COUNT = canManage ? 7 : 6;

  return (
    <div style={s.container}>
      {/* Header */}
      <div style={s.header}>
        <div style={s.headerLeft}>
          <span style={s.headerTitle}>Masking Policies</span>
          {policies.length > 0 && (
            <span style={s.countBadge}>{policies.length}</span>
          )}
        </div>
        {canManage && <button style={s.btnPrimary} onClick={handleOpenNew} disabled={formMode === 'new'} title={formMode === 'new' ? 'Finish the open form first' : 'Add a masking policy'}>+ Add policy</button>}
      </div>

      {/* Filter bar */}
      {!loading && policies.length > 0 && (
        <div style={s.toolbar}>
          <input
            style={s.filterInput}
            placeholder="Search schema, table, column, method..."
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
          <select style={s.filterSelect} value={filterSchema} onChange={e => setFilterSchema(e.target.value)}>
            <option value="all">All Schemas</option>
            {schemas.map(sc => <option key={sc} value={sc}>{sc}</option>)}
          </select>
          <select style={s.filterSelect} value={filterMethod} onChange={e => setFilterMethod(e.target.value)}>
            <option value="all">All Methods</option>
            {methodIds.map(m => {
              const info = methods.find(mt => mt.id === m);
              return <option key={m} value={m}>{info?.name || m}</option>;
            })}
          </select>
          <span style={s.count}>{filteredPolicies.length} of {policies.length}</span>
        </div>
      )}

      {ticked.length > 0 && formMode == null && (
        <div role="group" aria-label="Change the ticked policies" style={s.bulk}>
          <span style={{ fontWeight: 500 }}>{ticked.length === 1 ? '1 policy' : `${ticked.length} policies`}: exempt</span>
          <WhoSees roles={exempt.roles} people={exempt.people} users={users}
                   onRole={role => setExempt(x => ({ ...x, roles: flipped(x.roles, role) }))}
                   onPerson={name => setExempt(x => ({ ...x, people: flipped(x.people, name) }))} />
          <button style={s.btnPrimary} onClick={saveExempt} disabled={saving}>{saving ? 'Saving...' : 'Save for these'}</button>
          <button style={s.btnCancel} onClick={() => setTicked([])}>Cancel</button>
        </div>
      )}

      {/* Content */}
      <div style={s.content}>
        {error && (
          <div style={s.error}>
            <span>{error}</span>
            <div style={{ display: 'flex', gap: 8, marginLeft: 'auto' }}>
              <button onClick={loadPolicies} style={s.retryBtn}>Retry</button>
              <button onClick={() => setError(null)} style={s.dismissErrorBtn} aria-label="Dismiss error">&times;</button>
            </div>
          </div>
        )}

        {loading ? (
          <div style={s.emptyState}>
            <div style={s.emptyText}><Waiting label="Loading masking policies" /></div>
          </div>
        ) : policies.length === 0 && unread ? (
          <div style={s.emptyState}>
            <div style={s.emptyText}>The masking policies could not be read. Those that exist still apply.</div>
            <button style={{ ...s.actionBtn, marginTop: 12 }} onClick={loadPolicies}>Try again</button>
          </div>
        ) : policies.length === 0 && formMode !== 'new' ? (
          <div style={s.emptyState}>
            <div style={s.emptyIcon}>--</div>
            <div style={s.emptyTitle}>No masking policies configured</div>
            <div style={s.emptyText}>Add a policy to protect sensitive data in query results.</div>
            {canManage && <button style={{ ...s.btnPrimary, marginTop: 12 }} onClick={handleOpenNew}>+ Add policy</button>}
          </div>
        ) : (
          <WideTable className="havn-lines" style={s.table}>
            <thead>
              <tr>
                {canManage && <th style={{ ...s.th, width: 24 }}>
                  <input type="checkbox" aria-label="Tick all the policies shown" disabled={formMode != null} checked={filteredPolicies.length > 0 && filteredPolicies.every(p => ticked.includes(p.id))}
                         onChange={e => setTicked(e.target.checked ? filteredPolicies.map(p => p.id) : [])} />
                </th>}
                <SortTh label="Schema.Table" sortKey="target" current={sort.sortKey} dir={sort.sortDir} onToggle={sort.toggle} style={s.th} />
                <SortTh label="Column" sortKey="column_name" current={sort.sortKey} dir={sort.sortDir} onToggle={sort.toggle} style={s.th} />
                <SortTh label="Method" sortKey="method" current={sort.sortKey} dir={sort.sortDir} onToggle={sort.toggle} style={s.th} />
                <th style={s.th}>Exempt</th>
                <SortTh label="Created" sortKey="created_at" current={sort.sortKey} dir={sort.sortDir} onToggle={sort.toggle} style={s.th} />
                <th style={{ ...s.th, ...s.stays, zIndex: 2 }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {/* Inline new form at top */}
              {formMode === 'new' && (
                <PolicyFormRow
                  initial={formInitial}
                  methods={methods}
                  users={users}
                  onSave={handleSave}
                  onCancel={handleCloseForm}
                  saving={saving}
                  colSpan={COL_COUNT}
                />
              )}
              {filteredPolicies.length === 0 && formMode !== 'new' ? (
                <tr><td colSpan={COL_COUNT} style={{ ...s.td, color: 'var(--havn-text-dim)', textAlign: 'center' }}>No policies match filters</td></tr>
              ) : filteredPolicies.map(p => {
                // Inline edit form replaces this row
                if (formMode === p.id) {
                  return (
                    <PolicyFormRow
                      key={p.id}
                      initial={formInitial}
                      methods={methods}
                      users={users}
                      onSave={handleSave}
                      onCancel={handleCloseForm}
                      saving={saving}
                      colSpan={COL_COUNT}
                    />
                  );
                }
                return (
                  <tr key={p.id} style={s.row}>
                    {canManage && <td className="havn-lines-tick" style={s.td}>
                      <input type="checkbox" aria-label={`Tick ${p.schema_name}.${p.table_name}.${p.column_name}`} disabled={formMode != null}
                             checked={ticked.includes(p.id)} onChange={() => setTicked(t => flipped(t, p.id))} />
                    </td>}
                    <td style={s.td}>
                      <span style={{ fontWeight: 500 }}>{p.schema_name}</span>
                      <span style={{ color: 'var(--havn-text-dim)' }}>.</span>
                      <span>{p.table_name}</span>
                    </td>
                    <td style={s.td}>
                      <code style={s.code}>{p.column_name}</code>
                      <Beyond policy={p} onChange={canManage ? handlePeople : null} />
                    </td>
                    <td data-label={$t('Method')} style={s.td}>
                      <MethodBadge method={p.method} methods={methods} />
                      {configText(p.method_config) && <div style={{ fontSize: 12, color: 'var(--havn-text-secondary)' }}>{configText(p.method_config)}</div>}
                    </td>
                    <td data-label={$t('Exempt')} data-empty={!p.exempted_roles?.length && !p.exempted_users?.length ? '' : undefined} style={s.td}>
                      {(p.exempted_roles || []).map(r => <RoleBadge key={r} role={r} />)}
                      {(p.exempted_users || []).map(name => <RoleBadge key={`@${name}`} role={name} />)}
                      {!p.exempted_roles?.length && !p.exempted_users?.length && <span style={{ color: 'var(--havn-text-dim)', fontSize: 12 }}>{'–'}</span>}
                    </td>
                    <td data-label={$t('Created')} style={s.td}>
                      <span style={{ fontSize: 12, color: 'var(--havn-text-secondary)', whiteSpace: 'nowrap' }}>
                        {clockText(p.created_at) || '–'}
                        {p.created_by && <div>by <Name>{p.created_by}</Name></div>}
                      </span>
                    </td>
                    <td style={{ ...s.td, ...s.stays }}>
                      {canManage && <div style={{ display: 'flex', gap: 4, justifyContent: 'flex-end' }}>
                        <button style={s.actionBtn} onClick={() => handleEdit(p)} disabled={formMode != null} title={formMode != null ? 'Finish the open form first' : 'Edit'}>Edit</button>
                        <button style={s.actionBtnDanger} onClick={() => handleDelete(p)} disabled={formMode != null} title={formMode != null ? 'Finish the open form first' : 'Delete'}>Delete</button>
                      </div>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </WideTable>
        )}
      </div>
    </div>
  );
}

const s = {
  // Layout
  container: { display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden', background: 'var(--havn-bg)' },
  header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 12px', borderBottom: '1px solid var(--havn-border)' },
  headerLeft: { display: 'flex', alignItems: 'center', gap: 8 },
  headerTitle: { fontSize: 13, fontWeight: 600, color: 'var(--havn-text)' },
  countBadge: { fontSize: 11, fontWeight: 600, padding: '1px 7px', borderRadius: 10, background: 'color-mix(in srgb, var(--havn-accent) 15%, transparent)', color: 'var(--havn-accent)' },
  content: { flex: 1, overflow: 'auto', padding: 20 },

  // Toolbar / filters
  toolbar: { display: 'flex', gap: 8, padding: '8px 20px 0', alignItems: 'center', flexWrap: 'wrap' },
  filterInput: { padding: '5px 10px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 6, fontSize: 12, width: 260 },
  filterSelect: { padding: '5px 8px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 6, fontSize: 12 },
  bulk: { display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', margin: '8px 20px 0', padding: '8px 12px', fontSize: 12, border: '1px solid var(--havn-accent)', borderRadius: 6 },
  count: { fontSize: 12, color: 'var(--havn-text-dim)', marginLeft: 'auto' },

  // Table
  // Not collapsed: a line that belongs to the row is not drawn on a cell that stays while the rest scrolls.
  table: { width: '100%', borderCollapse: 'separate', borderSpacing: 0, fontSize: 13 },
  reach: { fontSize: 12, color: 'var(--havn-text-secondary)', marginTop: 4, maxWidth: 420, overflowWrap: 'anywhere' },
  warning: { fontSize: 12, color: 'var(--havn-yellow)' },
  // Sticky inside `content`, which scrolls and has 20px padding: top -20 pins
  // the header to the scroller's visible top edge rather than 20px below it.
  th: { textAlign: 'left', padding: '8px 12px', borderBottom: '1px solid var(--havn-border-light)', color: 'var(--havn-text-secondary)', fontSize: 11, textTransform: 'uppercase', position: 'sticky', top: -20, zIndex: 1, background: 'var(--havn-bg)' },
  // Header sort controls and the Condition toggle: buttons that look like the
  // text around them.
  sortBtn: { background: 'none', border: 'none', padding: 0, font: 'inherit', color: 'inherit', cursor: 'pointer', textAlign: 'left', textTransform: 'inherit', letterSpacing: 'inherit', userSelect: 'none' },
  // The buttons stay in view while a wide table scrolls under them.
  stays: { textAlign: 'right', position: 'sticky', right: 0, background: 'var(--havn-bg)' },
  td: { padding: '8px 12px', borderBottom: '1px solid var(--havn-border)', color: 'var(--havn-text)' },
  row: {},
  code: { background: 'color-mix(in srgb, var(--havn-accent) 8%, transparent)', padding: '1px 5px', borderRadius: 3, fontSize: 12, fontFamily: 'var(--havn-font-mono)', color: 'var(--havn-accent)' },

  // Buttons
  btnPrimary: { padding: '5px 14px', background: 'var(--havn-green)', color: 'var(--havn-on-green)', border: '1px solid var(--havn-green-border)', borderRadius: 'var(--havn-radius-lg)', cursor: 'pointer', fontSize: 11, fontWeight: 500, whiteSpace: 'nowrap' },
  btnCancel: { padding: '5px 14px', background: 'none', border: '1px solid var(--havn-border-light)', borderRadius: 'var(--havn-radius-lg)', color: 'var(--havn-text-secondary)', cursor: 'pointer', fontSize: 11, fontWeight: 500 },
  actionBtn: { padding: '3px 10px', background: 'var(--havn-btn-bg)', border: '1px solid var(--havn-btn-border)', borderRadius: 'var(--havn-radius)', cursor: 'pointer', fontSize: 11, fontWeight: 500, color: 'var(--havn-text)' },
  actionBtnDanger: { padding: '3px 10px', background: 'none', border: '1px solid var(--havn-border-light)', borderRadius: 'var(--havn-radius)', cursor: 'pointer', fontSize: 11, fontWeight: 500, color: 'var(--havn-red)' },

  // Error
  error: { display: 'flex', alignItems: 'center', gap: 8, padding: '8px 12px', background: 'color-mix(in srgb, var(--havn-red) 12%, transparent)', color: 'var(--havn-red)', borderRadius: 'var(--havn-radius-lg)', marginBottom: 16, fontSize: 13 },
  retryBtn: { padding: '2px 10px', background: 'none', border: '1px solid color-mix(in srgb, var(--havn-red) 40%, transparent)', borderRadius: 'var(--havn-radius)', color: 'var(--havn-red)', cursor: 'pointer', fontSize: 11, fontWeight: 500 },
  dismissErrorBtn: { background: 'none', border: 'none', color: 'var(--havn-red)', cursor: 'pointer', fontSize: 16, lineHeight: 1, padding: '0 4px' },

  // Empty state
  emptyState: { display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: '60px 20px', color: 'var(--havn-text-secondary)' },
  emptyIcon: { fontSize: 32, marginBottom: 12, opacity: 0.5, filter: 'grayscale(1)' },
  emptyTitle: { fontSize: 15, fontWeight: 600, marginBottom: 6, color: 'var(--havn-text)' },
  emptyText: { fontSize: 13, color: 'var(--havn-text-secondary)' },

  // Inline form row
  formRow: { padding: '12px 16px', background: 'color-mix(in srgb, var(--havn-accent) 4%, var(--havn-bg))', borderTop: '1px solid var(--havn-accent)', borderBottom: '1px solid var(--havn-accent)' },
  formRowHeader: { marginBottom: 10 },
  formRowTitle: { fontSize: 12, fontWeight: 600, color: 'var(--havn-accent)', textTransform: 'uppercase', letterSpacing: '0.3px' },
  formRowBody: { display: 'flex', flexDirection: 'column', gap: 10 },
  formFieldRow: { display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-start' },
  formField: { flex: 1, minWidth: 120 },
  formRowActions: { display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 12 },

  // Form fields
  label: { display: 'block', fontSize: 11, color: 'var(--havn-text-secondary)', marginBottom: 4, textTransform: 'uppercase', letterSpacing: '0.3px' },
  input: { padding: '5px 8px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 'var(--havn-radius)', fontSize: 12, width: '100%', boxSizing: 'border-box' },
  select: { padding: '5px 8px', background: 'var(--havn-bg-tertiary)', color: 'var(--havn-text)', border: '1px solid var(--havn-border-light)', borderRadius: 'var(--havn-radius)', fontSize: 12, width: '100%', boxSizing: 'border-box' },
  checkLabel: { display: 'flex', alignItems: 'center', gap: 4, color: 'var(--havn-text)', fontSize: 12, cursor: 'pointer' },

  // Method info
  methodInfo: { padding: '6px 10px', background: 'var(--havn-bg-tertiary)', borderRadius: 'var(--havn-radius)', border: '1px solid var(--havn-border-light)', fontSize: 11 },
  methodDescription: { color: 'var(--havn-text-secondary)' },
  exampleCode: { fontSize: 11, fontFamily: 'var(--havn-font-mono)', padding: '1px 4px', background: 'var(--havn-bg)', borderRadius: 3, color: 'var(--havn-text)' },
  exampleArrow: { color: 'var(--havn-text-dim)', fontSize: 12 },
};
