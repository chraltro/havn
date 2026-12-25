export function formatRowDelta(current, previous) {
  if (previous == null || current == null) return null;
  const delta = current - previous;
  if (delta === 0) return null;
  const sign = delta > 0 ? "+" : "";
  return `${sign}${delta.toLocaleString()}`;
}
