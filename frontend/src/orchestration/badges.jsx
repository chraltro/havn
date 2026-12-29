import React from "react";
import { s } from "./styles";

/* ------------------------------------------------------------------ */
/* Status badges                                                       */
/* ------------------------------------------------------------------ */

function statusStyle(status) {
  if (status === "success")
    return { background: "color-mix(in srgb, var(--havn-green) 15%, transparent)", color: "var(--havn-green)" };
  if (status === "failure" || status === "error")
    return { background: "color-mix(in srgb, var(--havn-red) 15%, transparent)", color: "var(--havn-red)" };
  if (status === "running")
    return { background: "color-mix(in srgb, var(--havn-accent) 15%, transparent)", color: "var(--havn-accent)" };
  if (status === "timeout")
    return { background: "color-mix(in srgb, orange 15%, transparent)", color: "orange" };
  if (status === "cancelled")
    return { background: "color-mix(in srgb, var(--havn-text-dim) 15%, transparent)", color: "var(--havn-text-dim)" };
  return { background: "color-mix(in srgb, var(--havn-text-dim) 12%, transparent)", color: "var(--havn-text-secondary)" };
}

export function StatusBadge({ status }) {
  return <span style={{ ...s.chip, ...statusStyle(status) }}>{status}</span>;
}

const TYPE_BADGE_CFG = {
  test:      { bg: "color-mix(in srgb, var(--havn-green) 18%, transparent)",   color: "var(--havn-green)",  label: "TEST" },
  ingest:    { bg: "color-mix(in srgb, cyan 18%, transparent)",                color: "cyan",               label: "ING" },
  transform: { bg: "color-mix(in srgb, var(--havn-accent) 18%, transparent)",  color: "var(--havn-accent)", label: "TRF" },
  export:    { bg: "color-mix(in srgb, orchid 18%, transparent)",              color: "orchid",             label: "EXP" },
};

export function TypeBadge({ type }) {
  const cfg = TYPE_BADGE_CFG[type] || { bg: "transparent", color: "var(--havn-text-secondary)", label: (type || "?").toUpperCase() };
  return <span style={{ ...s.chip, background: cfg.bg, color: cfg.color }}>{cfg.label}</span>;
}
