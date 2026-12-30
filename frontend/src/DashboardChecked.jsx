import { $tag } from "./words";
import React, { useEffect, useState } from "react";
import { api } from "./api";

const day = (at) => new Date(at).toLocaleDateString($tag(), { day: "numeric", month: "short", year: "numeric" });

/**
 * Who has checked the numbers on the dashboard, in its menu, and a press to put one's own name there or take it away.
 * The simple view says the same under the page.
 */
export default function DashboardChecked({ dashboardId, canWrite, Item, onDone }) {
  const [name, setName] = useState(undefined);
  useEffect(() => {
    let here = true;
    api.dashboardChecked(dashboardId).then((r) => here && setName(r.signed), () => {});
    return () => { here = false; };
  }, [dashboardId]);
  if (name === undefined || (!canWrite && !name)) return null;
  const said = !name ? "Nobody has checked the numbers yet"
    : name.holds ? `Checked by ${name.name}, ${day(name.at)}`
    : `${name.name} checked them ${day(name.at)}, and how they are worked out has changed since`;
  return (
    <>
      <div style={{ padding: "4px 10px", fontSize: 11, maxWidth: 220, color: "var(--havn-text-secondary)" }}>{said}</div>
      {canWrite && (
        <Item
          onClick={() => api.checkDashboard(dashboardId, !name?.holds).then((r) => { setName(r.signed); onDone?.(!!r.signed); })}
          title={name?.holds ? "Take the name off the page" : "Your name and the date stand under the page in the simple view until somebody changes how the numbers are worked out"}
        >
          {name?.holds ? "Take the name away" : "I have checked the numbers"}
        </Item>
      )}
    </>
  );
}
