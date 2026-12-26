import React from "react";

/**
 * A table with more columns than a phone is wide. It scrolls inside its own
 * box there (shell/phone.css), so the page around it stays put. On a wider
 * window the box does nothing.
 */
export default function WideTable(props) {
  return (
    <div className="havn-table-scroll">
      <table {...props} />
    </div>
  );
}
