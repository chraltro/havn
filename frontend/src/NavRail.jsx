import { useEffect, useState } from "react";
import { Icon } from "./shell/icons";
import { MoreSheet } from "./shell/MoreSheet";
import { SimpleViewLink } from "./shell/SimpleViewLink";
import usePhone from "./usePhone";
import { useCan } from "./AuthContext";

/*
 * The app's primary navigation: one icon per destination down the left edge,
 * with secondary items (simple view, agent, settings) pinned to the bottom. On
 * a phone it is a bottom bar with the primary destinations and "More", which
 * opens a sheet with the rest.
 */

const CSS = `
.havn-rail {
  width: 64px; flex-shrink: 0; display: flex; flex-direction: column; align-items: center;
  gap: 2px; padding: 10px 0; background: var(--havn-bg-tertiary);
  border-right: 1px solid var(--havn-border); z-index: 20;
}
.havn-rail-logo { background: none; border: none; padding: 0; margin-bottom: 12px; cursor: pointer; line-height: 0; }
.havn-rail-item {
  width: 54px; padding: 7px 0 5px; border-radius: var(--havn-radius); border: none; background: none;
  display: flex; flex-direction: column; align-items: center; gap: 3px; cursor: pointer;
  color: var(--havn-text-secondary); font: 500 10.5px var(--havn-font); position: relative;
  text-decoration: none; text-align: center;
}
.havn-rail-item svg { width: 18px; height: 18px; }
.havn-rail-item:hover { background: var(--havn-bg-secondary); color: var(--havn-text); }
.havn-rail-item:focus-visible { outline: 2px solid var(--havn-accent); outline-offset: 1px; }
.havn-rail-item[aria-current="page"], .havn-rail-item[aria-pressed="true"] {
  color: var(--havn-accent); background: color-mix(in srgb, var(--havn-accent) 13%, transparent);
}
.havn-rail-badge {
  position: absolute; top: 2px; right: 8px; min-width: 16px; height: 16px; padding: 0 4px;
  border-radius: 8px; background: var(--havn-red); color: var(--havn-on-red); font: 600 9.5px/16px var(--havn-font);
}
.havn-rail-spacer { flex: 1; }
@media (max-width: 900px) {
  .havn-rail {
    position: fixed; left: 0; right: 0; bottom: 0; width: auto; height: var(--phone-nav);
    flex-direction: row; justify-content: space-around; padding: 0 4px var(--phone-under);
    border-right: none; border-top: 1px solid var(--havn-border);
  }
  .havn-rail-logo, .havn-rail-spacer { display: none; }
  .havn-rail-item { width: auto; min-width: 0; min-height: 48px; flex: 1; }
}
`;

// `onPreload(id)` is called when the pointer or keyboard focus reaches a
// destination ("agent" for the agent button), so App can fetch its page
// before the click.
export default function NavRail({ sections, activeSection, onNavigate, onPreload, agentOpen, onToggleAgent, onOpenFiles, currentUser, onLogout, badges = {} }) {
  const phone = usePhone();
  const can = useCan();
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => {
    if (!phone) setMoreOpen(false);
  }, [phone]);
  const primary = sections.filter((s) => !s.secondary);
  const secondary = sections.filter((s) => s.secondary);
  return (
    <nav className="havn-rail" aria-label="Main navigation" data-havn-guide="tabs">
      <style>{CSS}</style>
      <button className="havn-rail-logo" onClick={() => onNavigate(primary[0].id)} aria-label="havn home" title="Home">
        <img src="/logo.svg" alt="" width="28" height="28" />
      </button>
      {primary.map((s) => (
        <RailItem key={s.id} section={s} index={sections.indexOf(s)} active={activeSection === s.id}
                  badge={badges[s.id]} onClick={() => onNavigate(s.id)} onPreload={() => onPreload?.(s.id)} />
      ))}
      <div className="havn-rail-spacer" />
      {phone ? (
        <button
          type="button"
          className="havn-rail-item"
          aria-haspopup="dialog"
          aria-expanded={moreOpen}
          aria-current={secondary.some((x) => x.id === activeSection) ? "page" : undefined}
          onClick={() => setMoreOpen(true)}
        >
          <Icon name="more" />
          More
        </button>
      ) : (
        <>
          <SimpleViewLink className="havn-rail-item" />
          {can("write") && (
            <button
              className="havn-rail-item"
              onClick={onToggleAgent}
              onMouseEnter={() => onPreload?.("agent")}
              onFocus={() => onPreload?.("agent")}
              aria-pressed={!!agentOpen}
              title="Toggle agent sidebar"
            >
              <Icon name="agent" />
              Agent
            </button>
          )}
          {secondary.map((s) => (
            <RailItem key={s.id} section={s} index={sections.indexOf(s)} active={activeSection === s.id}
                      onClick={() => onNavigate(s.id)} onPreload={() => onPreload?.(s.id)} />
          ))}
        </>
      )}
      {moreOpen && (
        <MoreSheet
          onClose={() => setMoreOpen(false)} sections={secondary} activeSection={activeSection}
          onNavigate={onNavigate} onOpenFiles={onOpenFiles} agentOpen={agentOpen}
          onToggleAgent={can("write") ? onToggleAgent : null} currentUser={currentUser} onLogout={onLogout}
        />
      )}
    </nav>
  );
}

function RailItem({ section, index, active, badge, onClick, onPreload }) {
  return (
    <button
      className="havn-rail-item"
      data-havn-tab=""
      data-secondary={section.secondary ? "true" : undefined}
      data-havn-active={active ? "true" : "false"}
      aria-current={active ? "page" : undefined}
      title={`${section.label} (Alt+${index + 1})`}
      onClick={onClick}
      onMouseEnter={onPreload}
      onTouchStart={onPreload}
      onFocus={onPreload}
    >
      <Icon name={section.icon} />
      {section.label}
      {badge > 0 && (
        <span className="havn-rail-badge" aria-label={`${badge} need attention`}>{badge > 99 ? "99+" : badge}</span>
      )}
    </button>
  );
}
