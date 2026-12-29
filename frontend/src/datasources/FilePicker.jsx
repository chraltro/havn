import React, { useRef, useState } from "react";
import { api } from "../api";
import { st } from "./styles";

/** Chooses a file on the person's own machine and puts it in the project's data folder. `onPicked` gets its path there. */
export function FilePicker({ accept, onPicked, disabled }) {
  const input = useRef(null);
  const [state, setState] = useState({});

  async function pick(e) {
    const file = e.target.files[0];
    if (!file) return;
    setState({ busy: true });
    try {
      const kept = await api.uploadFile(file);
      onPicked(kept.path);
      setState({ said: `${kept.name} is now ${kept.path} in the project.` });
    } catch (error) {
      setState({ error: `Upload failed: ${error.message}` });
    }
    // The same file can be chosen again after it was changed.
    if (input.current) input.current.value = "";
  }

  return (
    <div>
      <input ref={input} type="file" accept={accept} onChange={pick} style={{ display: "none" }} aria-label="File to upload" />
      <button type="button" style={{ ...st.btnSmall, marginTop: 4 }} disabled={disabled || state.busy} onClick={() => input.current?.click()}>
        {state.busy ? "Uploading…" : "Choose a file"}
      </button>
      {state.said && <span role="status" style={st.hint}>{state.said}</span>}
      {state.error && <span role="alert" style={{ ...st.hint, color: "var(--havn-red)" }}>{state.error}</span>}
    </div>
  );
}
