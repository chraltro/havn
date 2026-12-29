import { useState, useRef } from "react";
import { api } from "../api";
import { isPythonModelPath, pythonModelTemplate } from "../modelFiles";

/** The content of a notebook, for a new .dpnb file. */
function notebookTemplate(path) {
  const title = path.split("/").pop().replace(/\.dpnb$/, "");
  const cells = [
    { id: "cell_1", type: "markdown", source: `# ${title}` },
    { id: "cell_2", type: "sql", source: "SELECT 1 AS hello", outputs: [] },
  ];
  return JSON.stringify({ title, cells }, null, 2) + "\n";
}

/** The first lines of a new .sql file: a model says how it is built and in which schema. */
function modelHeading(path) {
  const parts = path.split("/");
  if (parts[0] !== "transform") return "";
  return `@config materialized=table${parts.length > 2 ? `, schema=${parts[1]}` : ""}\n\n`;
}

/** Creating, deleting and moving files from the sidebar. */
export function useFileActions({ loadFiles, addOutput, activeFile, setActiveFile, setFileContent, setDirty, openFile, tabs }) {
  // Delete confirmation dialog state
  const [deleteConfirm, setDeleteConfirm] = useState(null);
  const deleteResolveRef = useRef(null);

  async function createFile(path) {
    path = path.replace(/\\/g, "/");
    if (!path.trim()) return;
    const defaultContent = isPythonModelPath(path)
      ? pythonModelTemplate(path)
      : path.endsWith(".py")
      ? '# A DuckDB connection is available as `db`\n\n'
      : path.endsWith(".dpnb")
      ? notebookTemplate(path)
      : path.endsWith(".sql")
      ? `${modelHeading(path)}SELECT 1\n`
      : "";
    try {
      // createOnly: a PUT also overwrites, so a "new" file named after an
      // existing one replaced that file's content with the template.
      await api.saveFile(path, defaultContent, { createOnly: true });
      addOutput("info", `Created ${path}`);
      await loadFiles();
      openFile(path);
    } catch (e) {
      if (e.conflict) {
        addOutput("warn", `${path} already exists; opened it instead.`);
        openFile(path);
        return;
      }
      addOutput("error", `Failed to create: ${e.message}`);
    }
  }

  /** What the New dialog has made: in the tree, in Output and open in front of the one who made it. */
  async function openCreated(path) {
    if (!path) return loadFiles();
    addOutput("info", `Created ${path}`);
    await loadFiles();
    return openFile(path);
  }

  async function deleteFile(path) {
    path = path.replace(/\\/g, "/");

    const isTransform = path.startsWith("transform/") && (path.endsWith(".sql") || isPythonModelPath(path));
    const isSeed = path.endsWith(".csv") && path.startsWith("seeds/");
    let dropObject = false;

    if (isTransform || isSeed) {
      const parts = path.split("/");
      const fileName = parts[parts.length - 1];
      const name = fileName.replace(/\.(sql|csv|py)$/, "");
      const schema = isSeed ? "seeds" : (parts.length >= 3 ? parts[1] : "bronze");
      const choice = await new Promise((resolve) => {
        deleteResolveRef.current = resolve;
        setDeleteConfirm({ path, schema, name, hasObject: true });
      });
      if (choice === "cancel") return;
      dropObject = choice === "drop";
    } else {
      const choice = await new Promise((resolve) => {
        deleteResolveRef.current = resolve;
        setDeleteConfirm({ path, hasObject: false });
      });
      if (choice === "cancel") return;
    }

    try {
      const result = await api.deleteFile(path, dropObject);
      addOutput("info", `Deleted ${path}`);
      if (result.dropped) {
        addOutput("info", `Dropped ${result.dropped} from warehouse`);
      }
      tabs.forget(path);
      if (activeFile === path) {
        setActiveFile(null);
        setFileContent("");
        setDirty(false);
      }
      await loadFiles();
    } catch (e) {
      addOutput("error", `Failed to delete: ${e.message}`);
    }
  }

  async function moveFile(source, destination) {
    try {
      await api.moveFile(source, destination);
      addOutput("info", `Moved ${source} → ${destination}`);
      tabs.renamed(source, destination);
      if (activeFile === source) {
        setActiveFile(destination);
      }
      await loadFiles();
    } catch (e) {
      addOutput("error", `Failed to move: ${e.message}`);
    }
  }

  function resolveDeleteConfirm(choice) {
    setDeleteConfirm(null);
    if (deleteResolveRef.current) {
      deleteResolveRef.current(choice);
      deleteResolveRef.current = null;
    }
  }

  return { deleteConfirm, createFile, openCreated, deleteFile, moveFile, resolveDeleteConfirm };
}
