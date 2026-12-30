import { isNumeric, isTemporal } from "./columnTypes";

/* The query behind a widget that is put together by choosing: its SQL, and the names its columns come out with. */

export const AGG_OPTIONS = [
  { value: "", label: "Raw value" },
  { value: "SUM", label: "Sum" },
  { value: "AVG", label: "Average" },
  { value: "COUNT", label: "Count" },
  { value: "MIN", label: "Min" },
  { value: "MAX", label: "Max" },
  { value: "COUNT_DISTINCT", label: "Count distinct" },
];

export const FILTER_OPS = [
  { value: "=", label: "equals" },
  { value: "!=", label: "not equals" },
  { value: ">", label: "greater than" },
  { value: "<", label: "less than" },
  { value: ">=", label: "at least" },
  { value: "<=", label: "at most" },
  { value: "LIKE", label: "contains" },
  { value: "IS NULL", label: "is null" },
  { value: "IS NOT NULL", label: "is not null" },
];

export const DATE_GROUPING_OPTIONS = [
  { value: "", label: "Raw" },
  { value: "day", label: "Day" },
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
  { value: "quarter", label: "Quarter" },
  { value: "year", label: "Year" },
];

// When date grouping is active, numeric columns that have no explicit aggregation are added up.
// This prevents the common mistake of grouping by date but getting one row per original value.
function effectiveAggregations(columns, aggregations, dateGrouping) {
  const out = { ...aggregations };
  if (columns.some(c => dateGrouping?.[c.name])) {
    for (const col of columns) {
      if (!out[col.name] && !dateGrouping?.[col.name] && isNumeric(col.type)) out[col.name] = "SUM";
    }
  }
  return out;
}

/** The name each chosen column has in the rows buildSQL's query gives: `[source column, result column]`. */
export function resultNames({ columns, aggregations, dateGrouping, calculatedFields }) {
  const agg = effectiveAggregations(columns, aggregations, dateGrouping);
  return [
    ...columns.map(col => {
      const dg = dateGrouping?.[col.name];
      if (dg && isTemporal(col.type)) return [col.name, `${col.name}_${dg}`];
      if (agg[col.name] === "COUNT_DISTINCT") return [col.name, `${col.name}_count_distinct`];
      return [col.name, agg[col.name] ? `${col.name}_${agg[col.name].toLowerCase()}` : col.name];
    }),
    ...(calculatedFields || []).filter(cf => cf.name && cf.expression).map(cf => [cf.name, cf.name]),
  ];
}

/** The names typed for the chosen columns, under the names the rows have them by. */
export function namesInResult(config, typed) {
  return Object.fromEntries(resultNames(config).filter(([from]) => typed?.[from]).map(([from, to]) => [to, typed[from]]));
}

export function buildSQL(config) {
  const { table, columns, aggregations, dateGrouping, filters, orderBy, limit, calculatedFields } = config;
  if (!table || columns.length === 0) return "";

  const fqn = `${table.schema}.${table.name}`;
  const hasAgg = columns.some(c => aggregations[c.name]);
  const hasDateGroup = columns.some(c => dateGrouping?.[c.name]);
  const effectiveAgg = effectiveAggregations(columns, aggregations, dateGrouping);

  // SELECT clause
  const selectParts = columns.map(col => {
    const agg = effectiveAgg[col.name];
    const dg = dateGrouping?.[col.name];

    // Date grouping: wrap in DATE_TRUNC
    if (dg && isTemporal(col.type)) {
      const truncExpr = `DATE_TRUNC('${dg}', ${col.name})`;
      const alias = `${col.name}_${dg}`;
      return `${truncExpr} AS ${alias}`;
    }
    if (agg === "COUNT_DISTINCT") return `COUNT(DISTINCT ${col.name}) AS ${col.name}_count_distinct`;
    if (agg) return `${agg}(${col.name}) AS ${col.name}_${agg.toLowerCase()}`;
    return col.name;
  });

  // Calculated fields: add to SELECT
  const calcFields = (calculatedFields || []).filter(cf => cf.name && cf.expression);
  for (const cf of calcFields) {
    selectParts.push(`${cf.expression} AS ${cf.name}`);
  }

  // GROUP BY — all non-aggregated columns (using expressions, not aliases)
  // Calculated fields that use aggregation functions are excluded from GROUP BY
  const AGG_RE = /\b(SUM|AVG|COUNT|MIN|MAX|TOTAL|GROUP_CONCAT)\s*\(/i;
  const groupExprs = (hasAgg || hasDateGroup)
    ? [
        ...columns.filter(c => !effectiveAgg[c.name]).map(col => {
          const dg = dateGrouping?.[col.name];
          if (dg && isTemporal(col.type)) return `DATE_TRUNC('${dg}', ${col.name})`;
          return col.name;
        }),
        ...calcFields.filter(cf => !AGG_RE.test(cf.expression)).map(cf => cf.expression),
      ]
    : [];

  // WHERE
  const whereParts = filters
    .filter(f => f.column && f.op)
    .map(f => {
      if (f.op === "IS NULL") return `${f.column} IS NULL`;
      if (f.op === "IS NOT NULL") return `${f.column} IS NOT NULL`;
      if (f.op === "LIKE") return `${f.column} ILIKE '%${(f.value || "").replace(/'/g, "''")}%'`;
      return `${f.column} ${f.op} '${(f.value || "").replace(/'/g, "''")}'`;
    });

  // ORDER BY — use expressions for date-truncated columns
  const orderParts = orderBy
    .filter(o => o.column && o.dir)
    .map(o => {
      // Find the column to check if it has date grouping
      const col = columns.find(c => c.name === o.column);
      const dg = col && dateGrouping?.[col.name];
      if (dg && col && isTemporal(col.type)) {
        return `DATE_TRUNC('${dg}', ${o.column}) ${o.dir}`;
      }
      // A column that is added up is sorted by its sum: the rows it is the sum of are gone.
      const agg = col && effectiveAgg[col.name];
      if (agg === "COUNT_DISTINCT") return `COUNT(DISTINCT ${o.column}) ${o.dir}`;
      if (agg) return `${agg}(${o.column}) ${o.dir}`;
      return `${o.column} ${o.dir}`;
    });

  // Auto-add ORDER BY for date-grouped columns when no explicit order is set
  if (orderParts.length === 0 && hasDateGroup) {
    for (const col of columns) {
      const dg = dateGrouping?.[col.name];
      if (dg && isTemporal(col.type)) {
        orderParts.push(`DATE_TRUNC('${dg}', ${col.name}) ASC`);
        break;
      }
    }
  }

  let sql = `SELECT\n    ${selectParts.join(",\n    ")}\nFROM ${fqn}`;
  if (whereParts.length) sql += `\nWHERE ${whereParts.join("\n  AND ")}`;
  if (groupExprs.length) sql += `\nGROUP BY ${groupExprs.join(", ")}`;
  if (orderParts.length) sql += `\nORDER BY ${orderParts.join(", ")}`;
  if (limit) sql += `\nLIMIT ${limit}`;

  return sql;
}

/** The place in a query where the dashboard's period goes, with the date it is about. */
export const PERIOD_MARK = /\{\{\s*period(?:\s+([\w.]+))?\s*\}\}/gi;

export const sqlOf = ({ table, selectedColumns = [], aggregations = {}, dateGrouping = {}, filters = [], orderBy = [], rowLimit = 0, calculatedFields = [] }) =>
  buildSQL({ table, columns: selectedColumns, aggregations, dateGrouping, filters, orderBy, limit: rowLimit, calculatedFields });

/** Whether two queries are the same but for how they are set out. */
export const sameSql = (a, b) => (a || "").replace(/\s+/g, " ").replace(/;\s*$/, "").trim() === (b || "").replace(/\s+/g, " ").replace(/;\s*$/, "").trim();
