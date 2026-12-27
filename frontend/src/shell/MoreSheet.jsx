import React from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../FocusTrap";
import { Icon } from "./icons";
import { SimpleViewLink } from "./SimpleViewLink";

/**
 * What the bottom bar has no room for: the simple view, the files, the agent,
 * the secondary destinations, and the signed-in user. Opens from "More".
 */
export function MoreSheet({ onClose, sections, activeSection, onNavigate, onOpenFiles, agentOpen, onToggleAgent, currentUser, onLogout }) {
  const pick = (action) => () => {
    onClose();
    action();
  };
  // On the body: the bottom bar is a stacking context of its own, under the
  // hint cards and dialogs.
  return createPortal(
    <FocusTrap labelledBy="havn-more-title" className="havn-more-backdrop" onClick={onClose}>
      <div className="havn-more" onClick={(e) => e.stopPropagation()}>
        <div className="havn-more-head">
          <h2 id="havn-more-title">More</h2>
          <button type="button" onClick={onClose}>Close</button>
        </div>
        <SimpleViewLink className="havn-more-item" />
        {onOpenFiles && (
          <button type="button" className="havn-more-item" onClick={pick(onOpenFiles)}>
            <Icon name="files" />
            Files and tables
          </button>
        )}
        {onToggleAgent && (
          <button type="button" className="havn-more-item" onClick={pick(onToggleAgent)}>
            <Icon name="agent" />
            {agentOpen ? "Close the agent" : "Agent"}
          </button>
        )}
        {sections.map((s) => (
          <button
            key={s.id}
            type="button"
            className="havn-more-item"
            aria-current={activeSection === s.id ? "page" : undefined}
            onClick={pick(() => onNavigate(s.id))}
          >
            <Icon name={s.icon} />
            {s.label}
          </button>
        ))}
        {currentUser && (
          <div className="havn-more-user">
            <span className="havn-more-name">
              {currentUser.display_name || currentUser.username}
              <span className="havn-more-role">{currentUser.role}</span>
            </span>
            {currentUser.username !== "local" && (
              <button type="button" onClick={pick(onLogout)}>Logout</button>
            )}
          </div>
        )}
      </div>
    </FocusTrap>,
    document.body,
  );
}
