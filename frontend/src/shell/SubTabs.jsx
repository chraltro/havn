import { useEffect, useRef } from "react";
import { aboutTab, TUCKED, tabName } from "../navigation";
import { Icon } from "./icons";
import { Menu } from "./Menu";

/** The pages of a section. Those fewer people open stand under More, each with what it is for, and the open one always stands in the row. */
export function SubTabs({ tabs, shown, dirty, onGo, onPrepare, files, phone, children }) {
  const row = useRef(null);
  // The row may be wider than its place, with the open page out of sight.
  useEffect(() => {
    row.current?.querySelector('[data-havn-active="true"]')?.scrollIntoView?.({ block: "nearest", inline: "center" });
  }, [phone, shown]);
  const inRow = tabs.filter((t) => !TUCKED.has(t) || t === shown);
  const under = tabs.filter((t) => !inRow.includes(t));
  return (
    <div className="havn-subtabs-row">
      {files}
      {tabs.length > 0 && (
        <div ref={row} className="havn-subtabs" data-havn-hint="tab-bar" data-havn-guide="sub-tab-bar">
          {inRow.map((tab) => (
            <button
              key={tab} type="button" aria-current={shown === tab ? "page" : undefined} data-havn-tab="" data-havn-active={shown === tab ? "true" : "false"}
              onClick={() => onGo(tab)} onMouseEnter={() => onPrepare(tab)} onTouchStart={() => onPrepare(tab)} onFocus={() => onPrepare(tab)}
            >
              {tabName(tab)}{tab === "Editor" && dirty ? " *" : ""}
            </button>
          ))}
        </div>
      )}
      <Menu
        label="More" className="havn-subtabs-more" align={phone ? "right" : "left"}
        items={under.map((tab) => ({ label: tabName(tab), about: aboutTab(tab), onPick: () => onGo(tab), onPreload: () => onPrepare(tab) }))}
      />
      {children}
    </div>
  );
}

/** Opens and closes the files and tables beside the page. */
export function FilesToggle({ open, onToggle }) {
  const says = open ? "Hide files and tables" : "Show files and tables";
  return (
    <button type="button" className="havn-files-toggle" aria-pressed={open} aria-label={says} title={says} onClick={onToggle}>
      <Icon name="panel" />
    </button>
  );
}
