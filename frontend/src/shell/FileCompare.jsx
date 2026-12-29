import React, { useEffect, useRef } from "react";
import { DiffEditor } from "@monaco-editor/react";
import "../editor/monacoSetup";
import { defineHavnThemes } from "../editor/monacoThemes";
import { useTheme } from "../ThemeProvider";
import Waiting from "../Waiting";

/** Two versions of a file beside each other: the one on disk, and the one in the editor. */
export default function FileCompare({ disk, mine, language, names = ["On disk", "In your editor"], height = "46vh" }) {
  const { themeId } = useTheme();
  // Monaco throws when the texts go before the editor that shows them, so
  // the editor is told to leave them, and they are let go once it is gone.
  const models = useRef(null);
  useEffect(() => () => {
    const both = models.current;
    if (both) setTimeout(() => { both.original.dispose(); both.modified.dispose(); }, 0);
  }, []);
  return (
    <div>
      <div style={{ display: "flex", fontSize: 12, color: "var(--havn-text-secondary)", marginBottom: 4 }}>
        <span style={{ flex: 1 }}>{names[0]}</span><span style={{ flex: 1 }}>{names[1]}</span>
      </div>
      <div style={{ border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", overflow: "hidden" }}>
        <DiffEditor
          height={height} original={disk} modified={mine} language={language} theme={`havn-${themeId}`}
          keepCurrentOriginalModel keepCurrentModifiedModel onMount={(editor) => { models.current = editor.getModel(); }}
          beforeMount={defineHavnThemes} loading={<Waiting label="Loading the comparison" />}
          options={{ readOnly: true, renderSideBySide: true, useInlineViewWhenSpaceIsLimited: false, minimap: { enabled: false }, scrollBeyondLastLine: false, fontSize: 12, wordWrap: "on", hideUnchangedRegions: { enabled: true } }}
        />
      </div>
    </div>
  );
}
