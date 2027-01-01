import { useState, useEffect, useCallback, useMemo, useRef, Suspense } from "react";
import Waiting from "./Waiting";
import { api } from "./api";
import { setBuildAsker } from "./sharedBuild";
import { bindStatusLabel } from "./editor/editorStatus";
import OutputPanel from "./OutputPanel";
import OverviewPanel from "./OverviewPanel";
import HomePanel from "./HomePanel";
import NavRail from "./NavRail";
import { keepScreenFit } from "./fitScreen";
import { keepWritingInView } from "./whileWriting";
import { pullToLoad } from "./simple/pullToLoad";
import { keepTopInPlace } from "./simple/topInPlace";
import { TAB_TO_SECTION, SECTION_DEFAULT, placeForAgent, sectionsFor, tabAllowed, tabName } from "./navigation";
import RunSummary, { concerns } from "./RunSummary";
import SessionGate from "./SessionGate";
import ResizeHandle from "./ResizeHandle";
import useResizable from "./useResizable";
import Onboarding from "./Onboarding";
import ErrorBoundary from "./ErrorBoundary";
import { useQueuedAgentPrompts } from "./agent/agentPromptQueue";
import Hint from "./Hint";
import { useHintTriggerFn } from "./HintSystem";
import CommandPalette from "./CommandPalette";
import { useAuth, useCan } from "./AuthContext";
import { $locale } from "./words";
import CompanyBrand from "./looks/CompanyBrand";
import { WarehouseProvider, useWarehouse } from "./WarehouseContext";
import { PipelineProvider, usePipeline } from "./PipelineContext";
import { isModelFile, isRunnable, modelNameFromPath } from "./modelFiles";
import { preloadAll, whenIdle, PanelFallback } from "./lazyLoad";
import { preloadEverything, prepareSection, NewModelDialog, prepareTab, Editor, ShipPanel, DashboardsPage, NotebookPanel, ModelWorkbench, QueryPanel, TablesPanel, ReportsPanel, DataSourcesPanel, DAGPanel, GitReviewsPanel, OrchestrationPanel, SentinelPanel, DiffPanel, DocsPanel, QualityPanel, TidyPanel, UnitTestsPanel, PerformancePanel, LivePanel, AskPanel, MaskingPanel, GovernancePanel, WikiPanel, HistoryPanel, ResourcePanel, SettingsPanel, AgentSidebar, ModelNotebookView } from "./shell/pages";
import { putAway } from "./runCard";
import { styles } from "./shell/styles";
import { useCellSum } from "./table/cellSum";
import "./shell/phone.css";
import usePhone from "./usePhone";
import { notifyFilesChanged } from "./filesChanged";
import { useConfirm } from "./shell/useConfirm";
import { useTabNavigation } from "./shell/useTabNavigation";
import { useOnboarding } from "./shell/useOnboarding";
import { useRunStatus } from "./shell/useRunStatus";
import { usePalette } from "./shell/usePalette";
import { useShortcuts } from "./shell/useShortcuts";
import { useEditorBuffer } from "./shell/useEditorBuffer";
import { isExportScript, useEditorPreview } from "./shell/useEditorPreview";
import { useOpenFile } from "./shell/useOpenFile";
import { FileTabs } from "./shell/FileTabs";
import { useSaveAndRun } from "./shell/useSaveAndRun";
import { useFileActions } from "./shell/useFileActions";
import { AppHeader } from "./shell/AppHeader";
import WentBackNotice from "./shell/WentBackNotice";
import { Sidebar } from "./shell/Sidebar";
import { EditorFileActions } from "./shell/EditorFileActions";
import FileVersions from "./shell/FileVersions";
import { PlainEditor } from "./shell/PlainEditor";
import { AppDialogs } from "./shell/AppDialogs";

/* ------------------------------------------------------------------ */
/* Main app content                                                    */
/* ------------------------------------------------------------------ */

const OPEN_FILE_KEY = "havn_open_file";

function AppContent() {
  const { currentUser, handleLogout } = useAuth();
  const { tables, files, streams, loadErrors, known, loadFiles, refreshAll } = useWarehouse();
  const { running, output, runSummary, progress, addOutput, clearOutput, setRunSummary, runTransformAll, runStream, cancelPipeline, runLint, runCurrentScript, runSingleModel, runSelection, runContracts, runPipeline } = usePipeline();

  // A git checkout moved the server onto another warehouse (branch
  // warehouses): reload what the sidebar shows and say where the data is now.
  const handleBranchChange = useCallback((b) => {
    notifyFilesChanged();
    refreshAll();
    const name = b?.branch || "a detached HEAD";
    addOutput(
      "info",
      b?.active
        ? `Now on ${name}: showing its branch warehouse (${b.warehouse?.path}); unbuilt models are read from ${b.base?.label}.`
        : `Now on ${name}: showing the base warehouse.`,
    );
  }, [refreshAll, addOutput]);

  const [sidebarFilter, setSidebarFilter] = useState("");
  // Monaco instance as state (editorRef alone does not re-render the workbench).
  const [editorInstance, setEditorInstance] = useState(null);
  // Bind diagnostics summary for the editor toolbar ("binding...", "2 errors", "ok")
  const [bindStatus, setBindStatus] = useState(null);
  const [previewHeight, onPreviewResize, onPreviewResizeStart] = useResizable("havn_editor_preview_height", 200, 80, 600);

  const { confirmDialog, showConfirm, resolveConfirm, fileConflict, askConflict, resolveFileConflict } = useConfirm();
  setBuildAsker(showConfirm);

  // Hint system triggers
  const setHintTrigger = useHintTriggerFn();
  const { activeTab, setActiveTab, navigateToTab } = useTabNavigation({ setHintTrigger });

  useCellSum();
  const [selectedTable, setSelectedTable] = useState(null);

  // Derive active section from active tab
  const activeSection = TAB_TO_SECTION[activeTab] || "Overview";
  const can = useCan();
  const sections = useMemo(() => sectionsFor(can), [can]);
  useEffect(keepWritingInView, []);
  useEffect(keepScreenFit, []);
  useEffect(keepTopInPlace, []);
  useEffect(() => pullToLoad(), []);
  const currentSectionDef = sections.find(s => s.id === activeSection);
  const subTabs = currentSectionDef?.tabs || [];
  // A link or a shortcut to a page the role cannot use goes home, and the page is never
  // drawn, not even for the moment before the address changes.
  const shownTab = tabAllowed(activeTab, can) ? activeTab : "Overview";
  useEffect(() => {
    if (tabAllowed(activeTab, can)) return;
    addOutput("warn", `${activeTab} is not open to your role. This is Home.`);
    setActiveTab("Overview");
  }, [activeTab, can, setActiveTab, addOutput]);

  // Resizable panels
  const [sidebarWidth, onSidebarResize, onSidebarResizeStart] = useResizable("havn_sidebar_width", window.innerWidth >= 1600 ? 320 : 240, 150, 500);
  const [outputHeight, onOutputResize, onOutputResizeStart] = useResizable("havn_output_height", 80, 40, 500);
  const [outputCollapsed, setOutputCollapsed] = useState(() => localStorage.getItem("havn_output_collapsed") !== "false");
  const toggleOutputCollapsed = useCallback(() => {
    setOutputCollapsed(prev => {
      const next = !prev;
      localStorage.setItem("havn_output_collapsed", String(next));
      return next;
    });
  }, []);
  const phone = usePhone();
  const subTabsRef = useRef(null);
  // The row of tabs may be wider than the page, with the open one out of sight.
  useEffect(() => {
    subTabsRef.current?.querySelector('[data-havn-active="true"]')?.scrollIntoView?.({ block: "nearest", inline: "center" });
  }, [phone, activeTab]);
  // On a phone the output is one line over the bottom bar until it is opened,
  // and the choice made on a desktop is left alone.
  const [phoneOutputOpen, setPhoneOutputOpen] = useState(false);
  const outputIsCollapsed = phone ? !phoneOutputOpen : outputCollapsed;
  // The file sidebar opens over the page on a phone.
  const [filesOpen, setFilesOpen] = useState(false);
  // A query needs the width more than the list of files, which is there for who asks for it.
  const [queryFiles, setQueryFiles] = useState(() => localStorage.getItem("havn_query_files") === "true");
  const [agentWidth, onAgentResize, onAgentResizeStart] = useResizable("havn_agent_width", 340, 240, 600);

  // Editor navigation
  const editorRef = useRef(null);

  const {
    onboardingOpen, isSampleProject, handleOnboardingComplete, handleClearSample,
    confirmClearSample, showGuide,
  } = useOnboarding({ addOutput, showConfirm, setActiveTab });

  useEffect(() => {
    setHintTrigger("warehouseHasTables", tables.length > 0);
  }, [tables, setHintTrigger]);

  const [showNewDialog, setShowNewDialog] = useState(false);
  // A file that could not be opened or saved, said where the file would have been.
  const [fileProblem, setFileProblem] = useState(null);

  // Agent sidebar state
  const [agentSidebarOpen, setAgentSidebarOpen] = useState(false);
  // 'havn-agent-send' prompts (ReviewsPanel's AI Review button) sent while
  // the sidebar is closed, or open with its chunk still downloading, are
  // queued here and handed to it on mount.
  const agentPrompts = useQueuedAgentPrompts(() => setAgentSidebarOpen(true));

  // Once the first page has painted and the browser is idle, fetch the code
  // of every other one, so a click does not wait for a download.
  useEffect(() => whenIdle(() => {
    preloadEverything();
    preloadAll([NewModelDialog]);
  }), []);

  const { recentStatus, attentionCount, setAttentionCount, steps } = useRunStatus({ running, runSummary, setRunSummary });

  const { paletteOpen, setPaletteOpen, rememberFocusForPalette } = usePalette();

  const { saveShortcutRef } = useShortcuts({ navigateToTab, setPaletteOpen, rememberFocusForPalette, sections });

  const {
    activeFile, setActiveFile, activeFileRef, fileContent, setFileContent, fileLang, setFileLang,
    dirty, setDirty, dirtyRef, fileHashRef, fileContentRef, refreshFileHash, tabs: fileTabs,
  } = useEditorBuffer();

  const {
    preview, setPreview, previewError, setPreviewError, previewRunning, previewLabel, previewSql,
    previewCurrentFile, previewExport,
  } = useEditorPreview({ addOutput, activeFile, fileContent });

  const {
    goToLine, setGoToLine, notebookPath, modelNotebookName, setModelNotebookName,
    openFile, closeFile, closeOthers, resolveModelPath, openFileAtLine, reloadActiveFile,
  } = useOpenFile({
    files, loadFiles, addOutput, showConfirm, setActiveTab, activeFile, setActiveFile,
    activeFileRef, setFileContent, setFileLang, setDirty, dirtyRef, fileHashRef, setPreview,
    setPreviewError, fileContentRef, activeTab, askConflict, tabs: fileTabs, setFileProblem,
  });

  const {
    runOnSave, setRunOnSave, saveFile, runCurrentFile, handleRunSingleModel, formatCurrentFile,
    handleBuildSelection, handleRunLintWithReload,
  } = useSaveAndRun({
    running, addOutput, runTransformAll, runLint, runCurrentScript, runSingleModel, runSelection,
    runContracts, askConflict, setHintTrigger, activeFile, activeFileRef, fileContent,
    setFileContent, dirty, setDirty, dirtyRef, fileHashRef, fileContentRef, refreshFileHash, tabs: fileTabs, setFileProblem,
  });

  // An earlier version is put back with an ordinary save, and undo in the editor takes it away again.
  const [versionsOf, setVersionsOf] = useState(null);
  function putBack(text, when) {
    fileContentRef.current = text;
    dirtyRef.current = true;
    setFileContent(text);
    setDirty(true);
    addOutput("info", `Putting back ${activeFile} from ${when}`);
    saveFile();
  }

  // A link from elsewhere (the simple view's "open in the engineer view") names the file to open.
  const openFromLink = useRef(openFile);
  openFromLink.current = openFile;
  const tabAtLoad = useRef(activeTab);
  useEffect(() => {
    const url = new URL(window.location.href);
    const file = url.searchParams.get("file");
    if (file) {
      url.searchParams.delete("file");
      history.replaceState(history.state, "", url.pathname + url.search + url.hash);
      openFromLink.current(file);
      return;
    }
    // A reload of the editor comes back to the file that was open, if it is still there.
    const last = sessionStorage.getItem(OPEN_FILE_KEY);
    if (last && tabAtLoad.current === "Editor") {
      api.readFile(last).then(() => openFromLink.current(last), () => sessionStorage.removeItem(OPEN_FILE_KEY));
    }
  }, []);
  useEffect(() => {
    if (activeFile) sessionStorage.setItem(OPEN_FILE_KEY, activeFile);
    else sessionStorage.removeItem(OPEN_FILE_KEY);
  }, [activeFile]);

  const { deleteConfirm, createFile, openCreated, deleteFile, moveFile, resolveDeleteConfirm } = useFileActions({ loadFiles, addOutput, activeFile, setActiveFile, setFileContent, setDirty, openFile, tabs: fileTabs });

  function handleSelectTable(schema, name) {
    setSelectedTable(`${schema}.${name}`);
    setActiveTab("Tables");
  }

  function queryTable(schema, table) {
    navigateToTab("Query");
    window.__havn_prefill_query = { sql: `SELECT * FROM ${schema}.${table}`, name: table, run: true };
  }

  function showRows(sql) {
    navigateToTab("Query");
    window.__havn_prefill_query = { sql, run: true };
  }

  // SQL files under transform/ and the .py files there that define a model
  // function; a helper module opens in the plain editor.
  const isTransformFile = !!activeFile && isModelFile(activeFile, fileContent);
  const isPythonModel = isTransformFile && activeFile.endsWith(".py");
  // Ctrl/Cmd+S saves only while a dirty file is open in the editor (notebooks
  // have their own save).
  saveShortcutRef.current = activeTab === "Editor" && activeFile && dirty && !activeFile.endsWith(".dpnb")
    ? () => saveFile() : null;
  const bindStatusText = bindStatusLabel(bindStatus);

  const editorElement = (
    <Editor
      content={fileContent}
      language={fileLang}
      onChange={(val) => {
        fileContentRef.current = val; // a save right after the keystroke reads this
        dirtyRef.current = true;
        setFileContent(val);
        setDirty(true);
      }}
      activeFile={activeFile}
      user={currentUser?.username}
      readOnly={!can("write")}
      dirty={dirty}
      onReloadFile={(path, text) => {
        // A column rename wrote this file. The buffer is
        // replaced with what the server wrote, so there is
        // nothing left to save.
        if (path !== activeFileRef.current) return;
        setFileContent(text);
        setDirty(false);
        refreshFileHash(path);
      }}
      onMount={(editor) => { editorRef.current = editor; setEditorInstance(editor); }}
      goToLine={goToLine}
      onFormat={can("write") && activeFile?.endsWith(".sql") ? formatCurrentFile : undefined}
      onPreview={activeFile?.endsWith(".sql") || isPythonModel ? previewCurrentFile : isExportScript(activeFile) ? previewExport : undefined}
      onStatus={setBindStatus}
      onOpenModel={(path, line, col) => openFileAtLine(path, line || 1, col || 1)}
      onPreviewCte={(sql, name) => previewSql(sql, name ? `CTE ${name}` : "CTE")}
    />
  );

  const showFiles = phone && filesOpen;
  // Files and the agent cover the page on a phone, so going somewhere closes them.
  const goTo = (tab) => {
    setFilesOpen(false);
    if (phone) setAgentSidebarOpen(false);
    navigateToTab(tab);
  };

  const fullWidthPage = activeSection === "Overview" || activeSection === "Ship" || (activeTab === "Query" && !queryFiles);

  return (
    <div style={styles.frame} className="havn-frame">
    <NavRail
      sections={sections}
      activeSection={activeSection}
      onNavigate={(id) => goTo(SECTION_DEFAULT[id])}
      onPreload={(id) => prepareSection(id, can)}
      agentOpen={agentSidebarOpen}
      onToggleAgent={() => { setFilesOpen(false); setAgentSidebarOpen((v) => !v); }}
      onOpenFiles={() => { setAgentSidebarOpen(false); setFilesOpen(true); }}
      currentUser={currentUser}
      onLogout={handleLogout}
      badges={{ Observe: attentionCount }}
    />
    <div style={styles.container} className="havn-shell">
      {/* Top bar: where you are, the omnibox, run status, actions, env, user */}
      <AppHeader
        currentUser={currentUser} handleLogout={handleLogout} running={running}
        steps={steps} cancelPipeline={cancelPipeline} runContracts={runContracts} runPipeline={runPipeline}
        handleBranchChange={handleBranchChange} showConfirm={showConfirm} activeTab={activeTab}
        currentSectionDef={currentSectionDef} subTabs={subTabs} recentStatus={recentStatus}
        setPaletteOpen={setPaletteOpen} rememberFocusForPalette={rememberFocusForPalette}
        handleRunLintWithReload={handleRunLintWithReload} navigateToTab={navigateToTab}
      />

      <WentBackNotice onNews={refreshAll} />
      <div style={styles.main}>
        {/* Sidebar */}
        {(!fullWidthPage || showFiles) && (
        <Sidebar
          tables={tables} files={files} loadErrors={loadErrors} known={known} refreshAll={refreshAll}
          sidebarFilter={sidebarFilter} setSidebarFilter={setSidebarFilter} activeTab={activeTab}
          selectedTable={selectedTable} sidebarWidth={sidebarWidth}
          setShowNewDialog={setShowNewDialog} activeFile={activeFile}
          openFile={(path, opts) => { setFilesOpen(false); openFile(path, opts); }}
          createFile={createFile} deleteFile={deleteFile} moveFile={moveFile}
          handleSelectTable={(schema, name) => { setFilesOpen(false); handleSelectTable(schema, name); }}
          open={showFiles} onClose={() => setFilesOpen(false)}
        />
        )}

        {!fullWidthPage && (
          <div className="havn-sidebar" style={{ display: "flex" }}>
            <ResizeHandle
              direction="horizontal"
              onResize={onSidebarResize}
              onResizeStart={onSidebarResizeStart}
            />
          </div>
        )}

        {/* Content */}
        <div style={styles.content} role="main">
          {/* Sub-tab bar (shown when section has multiple tabs) */}
          {subTabs.length > 0 && (
            <div ref={subTabsRef} className="havn-subtabs" style={styles.subTabBar} data-havn-hint="tab-bar" data-havn-guide="sub-tab-bar">
              {subTabs.map((tab) => (
                <button
                  aria-current={shownTab === tab ? "page" : undefined}
                  key={tab}
                  data-havn-tab=""
                  data-havn-active={shownTab === tab ? "true" : "false"}
                  onClick={() => navigateToTab(tab)}
                  onMouseEnter={() => prepareTab(tab, can)}
                  onTouchStart={() => prepareTab(tab, can)}
                  onFocus={() => prepareTab(tab, can)}
                  style={shownTab === tab ? styles.subTabActive : styles.subTab}
                >
                  {tab === "Editor" && dirty ? tab + " *" : tabName(tab)}
                </button>
              ))}
              {phone && shownTab === "Editor" && (
                <button type="button" className="havn-open-files" style={styles.btn} onClick={() => setFilesOpen(true)}>Files</button>
              )}
              {!phone && shownTab === "Query" && (
                <button type="button" aria-pressed={queryFiles} style={{ ...styles.subTab, marginLeft: "auto" }} title={queryFiles ? "Close the list of files" : "Show the list of files"}
                        onClick={() => { localStorage.setItem("havn_query_files", String(!queryFiles)); setQueryFiles(!queryFiles); }}>
                  {queryFiles ? "Hide files" : "Files"}
                </button>
              )}
              {/* Editor file actions inline */}
              {activeFile && shownTab === "Editor" && !activeFile.endsWith(".dpnb") && (
                <EditorFileActions
                  running={running} bindStatus={bindStatus} activeFile={activeFile} dirty={dirty}
                  setGoToLine={setGoToLine} runOnSave={runOnSave} setRunOnSave={setRunOnSave}
                  saveFile={saveFile} runCurrentFile={runCurrentFile}
                  isTransformFile={isTransformFile} runnable={isRunnable(activeFile, fileContent)} bindStatusText={bindStatusText}
                  previewExport={isExportScript(activeFile) ? previewExport : undefined} previewRunning={previewRunning}
                  onVersions={() => setVersionsOf(activeFile)}
                />
              )}
            </div>
          )}

          {shownTab === "Editor" && (
            <FileTabs
              paths={fileTabs.paths} activeFile={activeFile} isDirty={fileTabs.isDirty}
              onOpen={openFile} onClose={closeFile} onCloseOthers={closeOthers}
            />
          )}

          {fileProblem && (
            <div role="alert" style={styles.fileProblem}>
              <span><strong>{fileProblem.what}.</strong> {fileProblem.why}</span>
              <button type="button" style={styles.btn} onClick={() => setFileProblem(null)}>OK</button>
            </div>
          )}

          {/* Panel */}
          <div style={styles.panel} data-havn-guide="main-panel">
            {/* One boundary for every page: a page still downloading shows
                the loading state in its place, and the shell around it stays
                put. A chunk that fails to download reaches the page's own
                ErrorBoundary, which offers a reload. */}
            <Suspense fallback={<PanelFallback />}>
            {shownTab === "Overview" && (
              <ErrorBoundary name="Overview">
                <HomePanel
                  running={running}
                  refreshKey={tables}
                  onNavigate={navigateToTab}
                  onOpenFile={(path, line) => (line ? openFileAtLine(path, line, 1) : openFile(path))}
                  onRunPipeline={() => runPipeline()}
                  onQuery={showRows}
                  onClearSample={confirmClearSample}
                  onAttentionCount={setAttentionCount}
                  showConfirm={showConfirm}
                  firstRun={
                <OverviewPanel
                  onNavigate={navigateToTab}
                  onSelectTable={handleSelectTable}
                  onOpenFile={openFile}
                  onRunStream={(name, force) => {
                    if (name) runStream(name, force);
                    else {
                      const names = Object.keys(streams);
                      if (names.length > 0) runStream(names[0], force);
                      else addOutput("warn", "No streams defined in project.yml");
                    }
                  }}
                  streams={streams}
                  showConfirm={showConfirm}
                  onClearSample={handleClearSample}
                  refreshKey={tables}
                />
                  }
                />
              </ErrorBoundary>
            )}
            {shownTab === "Ship" && (
              <ErrorBoundary name="Ship">
                <ShipPanel
                  running={running}
                  showConfirm={showConfirm}
                  addOutput={addOutput}
                  onOpenFile={openFile}
                  onNavigate={navigateToTab}
                  onMerged={() => { notifyFilesChanged(); refreshAll(); }}
                />
              </ErrorBoundary>
            )}
            {shownTab === "Dashboards" && (
              <ErrorBoundary name="Dashboards">
                <DashboardsPage showConfirm={showConfirm} />
              </ErrorBoundary>
            )}
            {shownTab === "Editor" && (
              activeFile?.endsWith(".dpnb") ? (
                <ErrorBoundary name="Notebook">
                  <NotebookPanel openPath={notebookPath} />
                </ErrorBoundary>
              ) : (
              <ErrorBoundary name="Editor">
                {isTransformFile ? (
                <ModelWorkbench
                  activeFile={activeFile}
                  language={isPythonModel ? "python" : "sql"}
                  content={fileContent}
                  dirty={dirty}
                  running={running}
                  editor={editorInstance}
                  preview={preview}
                  previewError={previewError}
                  previewRunning={previewRunning}
                  previewLabel={previewLabel}
                  onPreview={previewCurrentFile}
                  onPreviewSql={previewSql}
                  onClearPreview={() => { setPreview(null); setPreviewError(null); }}
                  onSave={() => saveFile()}
                  onBuild={async (modelName) => {
                    // The workbench knows the model's real name, which a nested
                    // folder or @config schema= makes different from the path.
                    if (!modelName) return handleRunSingleModel();
                    if (dirty && !(await saveFile({ runAfter: false }))) return;
                    await runSingleModel(modelName);
                  }}
                  onBuildDownstream={handleBuildSelection}
                  onOpenFile={openFile}
                  onOpenDag={() => navigateToTab("DAG")}
                  onNewTest={can("write") ? () => setShowNewDialog("test") : undefined}
                  onEditContent={(text) => { fileContentRef.current = text; setFileContent(text); setDirty(true); }}
                >
                  {editorElement}
                </ModelWorkbench>
                ) : (
                <PlainEditor
                  previewHeight={previewHeight} onPreviewResize={onPreviewResize}
                  onPreviewResizeStart={onPreviewResizeStart} preview={preview}
                  setPreview={setPreview} previewError={previewError}
                  setPreviewError={setPreviewError} previewRunning={previewRunning}
                  editorElement={editorElement}
                />
                )}
              </ErrorBoundary>
              )
            )}
            {shownTab === "Query" && <ErrorBoundary name="Query"><QueryPanel addOutput={addOutput} canDrop={!currentUser || currentUser.role === "admin"} showConfirm={showConfirm} onTablesChanged={refreshAll} onOpenModel={async (key) => { openFile(await resolveModelPath(key)); }} /></ErrorBoundary>}
            {shownTab === "Tables" && <ErrorBoundary name="Tables"><TablesPanel waiting={!known.tables} loadError={loadErrors.tables} onRetry={refreshAll} selectedTable={selectedTable} onQueryTable={queryTable} tables={tables} onSelectTable={handleSelectTable} onShowAll={() => setSelectedTable(null)} onTidy={can("write") ? () => navigateToTab("Tidy up models") : undefined} /></ErrorBoundary>}
            {shownTab === "Reports" && <ErrorBoundary name="Reports"><ReportsPanel showConfirm={showConfirm} onNavigate={navigateToTab} /></ErrorBoundary>}
            {shownTab === "Data Sources" &&<ErrorBoundary name="Data Sources"><DataSourcesPanel tables={tables} addOutput={addOutput} showConfirm={showConfirm} onDataChanged={refreshAll} /></ErrorBoundary>}

            {shownTab === "DAG" && <ErrorBoundary name="DAG"><DAGPanel onOpenFile={openFile} showConfirm={showConfirm} /></ErrorBoundary>}
            {shownTab === "Git" && <ErrorBoundary name="Git"><GitReviewsPanel showConfirm={showConfirm} onNavigate={navigateToTab} /></ErrorBoundary>}
            {shownTab === "Orchestration" && <ErrorBoundary name="Orchestration"><OrchestrationPanel showConfirm={showConfirm} onOpenFile={openFile} /></ErrorBoundary>}
            {shownTab === "Schema drift" && <ErrorBoundary name="Schema drift"><SentinelPanel /></ErrorBoundary>}
            {shownTab === "Diff" && <ErrorBoundary name="Diff"><DiffPanel api={api} addOutput={addOutput} /></ErrorBoundary>}
            {shownTab === "Docs" && <ErrorBoundary name="Docs"><DocsPanel /></ErrorBoundary>}
            {shownTab === "Quality" && <ErrorBoundary name="Quality"><QualityPanel onNavigate={navigateToTab} addOutput={addOutput} onQuery={showRows} onOpenFile={openFile} /></ErrorBoundary>}
            {shownTab === "Tidy up models" && <ErrorBoundary name="Tidy up models"><div className="hv-tidy-page"><TidyPanel locale={$locale()} onBuilt={refreshAll} /></div></ErrorBoundary>}
            {shownTab === "Unit Tests" && <ErrorBoundary name="Unit Tests"><UnitTestsPanel /></ErrorBoundary>}
            {shownTab === "Performance" && <ErrorBoundary name="Performance"><PerformancePanel /></ErrorBoundary>}
            {shownTab === "Live" && <ErrorBoundary name="Live"><LivePanel /></ErrorBoundary>}
            {shownTab === "Ask" && <ErrorBoundary name="Ask"><AskPanel /></ErrorBoundary>}
            {shownTab === "Masking" && <ErrorBoundary name="Masking"><MaskingPanel showConfirm={showConfirm} /></ErrorBoundary>}
            {shownTab === "Governance" && <ErrorBoundary name="Governance"><GovernancePanel showConfirm={showConfirm} /></ErrorBoundary>}
            {shownTab === "Wiki" && <ErrorBoundary name="Wiki"><WikiPanel /></ErrorBoundary>}
            {shownTab === "Runs" && <ErrorBoundary name="Runs"><HistoryPanel onOpenFile={openFile} onNavigate={navigateToTab} /></ErrorBoundary>}
            {shownTab === "Resources" && <ErrorBoundary name="Resources"><ResourcePanel /></ErrorBoundary>}
            {shownTab === "Settings" && <ErrorBoundary name="Settings"><SettingsPanel onShowGuide={showGuide} showConfirm={showConfirm} /></ErrorBoundary>}
            </Suspense>
          </div>

          {/* Run summary */}
          {runSummary && (shownTab !== "Editor" || !isTransformFile || concerns(runSummary, modelNameFromPath(activeFile))) && (
            <div data-havn-hint="run-summary">
              <RunSummary
                summary={runSummary}
                onNavigate={navigateToTab}
                onDismiss={() => { putAway(runSummary); setRunSummary(null); }}
                onOpenFailure={(f) => openFileAtLine(f.file || f.name, f.line || 1, 1)}
              />
            </div>
          )}

          {/* Output */}
          {!phone && !outputCollapsed && <ResizeHandle
            direction="vertical"
            onResize={(delta) => onOutputResize(-delta)}
            onResizeStart={onOutputResizeStart}
          />}
          {(!phone || running || output.length > 0) && <div data-havn-guide="output" style={{ flexShrink: 0 }}>
            {running && progress > 0 && (
              <div style={{ height: 3, background: "var(--havn-bg-secondary)", width: "100%" }}>
                <div style={{ height: 3, background: "var(--havn-accent)", width: `${Math.round(progress * 100)}%`, transition: "width 0.3s ease" }} />
              </div>
            )}
            <OutputPanel output={output} onClear={clearOutput} height={phone ? null : outputCollapsed ? 28 : outputHeight} onOpenFile={openFileAtLine} running={running} progress={progress} collapsed={outputIsCollapsed} onToggleCollapse={phone ? () => setPhoneOutputOpen((v) => !v) : toggleOutputCollapsed} tip={!onboardingOpen && <Hint page={activeTab} onNavigate={navigateToTab} />} />
          </div>}
        </div>

        {/* Agent sidebar */}
        {agentSidebarOpen && (
          <>
            <ResizeHandle
              direction="horizontal"
              onResize={(d) => onAgentResize(-d)}
              onResizeStart={onAgentResizeStart}
            />
            <div className="havn-agent" style={{ ...styles.agentPanel, width: agentWidth }} aria-label="Agent">
              <ErrorBoundary name="Agent Sidebar">
                <Suspense fallback={<PanelFallback />}>
                <AgentSidebar
                  showConfirm={showConfirm}
                  isOpen={agentSidebarOpen}
                  onToggle={() => setAgentSidebarOpen(false)}
                  onFileChanged={() => { reloadActiveFile(); refreshAll(); }}
                  onOpenFile={(path, opts) => { if (phone) setAgentSidebarOpen(false); openFile(path, opts); }}
                  onSelectTable={(schema, name) => { if (phone) setAgentSidebarOpen(false); handleSelectTable(schema, name); }}
                  place={placeForAgent({ activeTab, activeFile, dirty, selectedTable })}
                  pendingPrompt={agentPrompts.pendingPrompt}
                  onPromptConsumed={agentPrompts.onPromptConsumed}
                  onListeningChange={agentPrompts.onListeningChange}
                />
                </Suspense>
              </ErrorBoundary>
            </div>
          </>
        )}
      </div>

      <Onboarding onComplete={handleOnboardingComplete} isOpen={onboardingOpen} onNavigate={navigateToTab} tables={tables} onSelectTable={handleSelectTable} files={files} onOpenFile={openFile} isSample={isSampleProject} onClearSample={confirmClearSample} />

      {versionsOf && versionsOf === activeFile && (
        <FileVersions
          path={versionsOf} mine={fileContent} language={fileLang} canWrite={can("write")}
          onPutBack={putBack} onClose={() => setVersionsOf(null)}
        />
      )}

      <AppDialogs
        deleteConfirm={deleteConfirm} resolveDeleteConfirm={resolveDeleteConfirm}
        fileConflict={fileConflict} resolveFileConflict={resolveFileConflict}
        confirmDialog={confirmDialog} resolveConfirm={resolveConfirm}
      />

      {/* Model notebook view overlay */}
      {modelNotebookName && (
        <div style={{ position: "fixed", inset: 0, background: "var(--havn-bg)", zIndex: 900, overflow: "auto", padding: "16px" }}>
          <ErrorBoundary name="Model notebook">
            <Suspense fallback={<PanelFallback />}>
              <ModelNotebookView
                modelName={modelNotebookName}
                onClose={() => setModelNotebookName(null)}
                onSaved={() => { loadFiles(); }}
                showConfirm={showConfirm}
              />
            </Suspense>
          </ErrorBoundary>
        </div>
      )}

      {/* New model/notebook/ingest dialog */}
      {showNewDialog && (
        <ErrorBoundary name="New file dialog">
          <Suspense fallback={null}>
            <NewModelDialog
              about={isTransformFile ? modelNameFromPath(activeFile) : ""}
              start={showNewDialog === "test" ? "test" : "model"}
              onClose={() => setShowNewDialog(false)}
              onCreated={(result) => (result.already ? openFile(result.path) : openCreated(result.path))}
            />
          </Suspense>
        </ErrorBoundary>
      )}

      {/* Command palette (Ctrl+K / Cmd+K) */}
      <CommandPalette
        isOpen={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onOpened={loadFiles}
        files={files}
        tables={tables}
        streams={streams}
        onOpenFile={(path) => { openFile(path); }}
        onSelectTable={handleSelectTable}
        onNavigate={(tab) => { navigateToTab(tab); }}
        onRunStream={(name) => { runStream(name); }}
      />
    </div>
    </div>
  );
}

/** Bridge component that provides PipelineProvider with access to WarehouseContext */
function WarehouseConsumerBridge({ children, onPipelineComplete }) {
  const { loadTables, refreshAll } = useWarehouse();
  const handleComplete = useCallback(() => {
    refreshAll();
    onPipelineComplete?.();
    // Notify all panels to refresh their data
    window.dispatchEvent(new CustomEvent("havn-data-changed"));
  }, [refreshAll, onPipelineComplete]);
  return (
    <PipelineProvider onTablesChanged={loadTables} onPipelineComplete={handleComplete}>
      {children}
    </PipelineProvider>
  );
}

/** Detect embed mode from URL hash */
function isEmbedMode() {
  const hash = window.location.hash.replace(/^#/, "");
  return new URLSearchParams(hash).get("embed") === "true";
}

/** Root App: wraps inner content with Warehouse + Pipeline providers */
export default function App() {
  const { authChecked, isAuthenticated, unreachable, retry } = useAuth();

  const setHintTrigger = useHintTriggerFn();
  const onPipelineComplete = useCallback(() => {
    setHintTrigger("pipelineJustCompleted", true);
    setHintTrigger("pipelineRanThisSession", true);
  }, [setHintTrigger]);

  if (!authChecked && unreachable) {
    return (
      <div style={{ ...styles.loading, flexDirection: "column", gap: "12px" }} role="alert">
        <div>The server does not answer. This page tries again by itself.</div>
        <button onClick={retry} style={styles.btn}>Try now</button>
      </div>
    );
  }
  if (!authChecked) {
    return <div style={styles.loading}><Waiting label="Checking who is signed in" /></div>;
  }

  // Embed mode: render only the dashboard with no chrome
  if (isEmbedMode()) {
    return (
      <SessionGate><WarehouseProvider enabled={isAuthenticated}><CompanyBrand>
        <div style={{ height: "100vh", background: "var(--havn-bg)", color: "var(--havn-text)", fontFamily: "var(--havn-font)" }}>
          <ErrorBoundary name="Dashboard">
            <Suspense fallback={<PanelFallback fullScreen />}>
              <DashboardsPage embedMode={true} />
            </Suspense>
          </ErrorBoundary>
        </div>
      </CompanyBrand></WarehouseProvider></SessionGate>
    );
  }

  return (
    <SessionGate>
      <WarehouseProvider enabled={isAuthenticated}><CompanyBrand>
        <WarehouseConsumerBridge onPipelineComplete={onPipelineComplete}>
          <AppContent />
        </WarehouseConsumerBridge>
      </CompanyBrand></WarehouseProvider>
    </SessionGate>
  );
}
