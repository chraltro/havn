import React, { useRef, useState } from "react";
import { useTr } from "./widgetEditorCopy";

/** The longest side of a picture kept in a dashboard, and the most it may take up there. */
const SIDE = 1600;
const MOST = 700_000;

const read = (file) => new Promise((done, fail) => {
  const r = new FileReader();
  r.onload = () => done(r.result);
  r.onerror = () => fail(r.error);
  r.readAsDataURL(file);
});

const load = (url) => new Promise((done, fail) => {
  const img = new Image();
  img.onload = () => done(img);
  img.onerror = () => fail(new Error("not a picture"));
  img.src = url;
});

/** A picture as an address of its own, made smaller when it is a large photo. */
async function pictureOf(file) {
  const url = await read(file);
  const img = await load(url);
  if (url.length <= MOST) return url;
  for (const side of [SIDE, SIDE / 2, SIDE / 4]) {
    const scale = Math.min(1, side / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(img.naturalWidth * scale);
    canvas.height = Math.round(img.naturalHeight * scale);
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    const small = canvas.toDataURL("image/webp", 0.85);
    if (small.length <= MOST) return small;
  }
  throw new Error("too large");
}

/** The settings of a widget that shows what it is given: a note, a picture or a line. */
export default function StillForm({ type, config, setConfig, title, setTitle, st }) {
  const tr = useTr();
  const picker = useRef(null);
  const [problem, setProblem] = useState(null);
  const upd = (patch) => setConfig((prev) => ({ ...prev, ...patch }));
  const own = config.image_url?.startsWith("data:");

  async function choose(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setProblem(null);
    try {
      upd({ image_url: await pictureOf(file) });
    } catch {
      setProblem(tr("That file could not be read as a picture. Choose a PNG, JPEG, WebP or SVG file."));
    }
  }

  if (type === "divider") return <div style={st.formSection}><p style={{ margin: 0, fontSize: 13 }}>{tr("A line across the page has no settings.")}</p></div>;
  return (
    <>
      <div style={{ ...st.section, paddingBottom: 14 }}>
        <label style={st.sectionTitle2} htmlFor="havn-still-title">{tr("Title")}</label>
        <input id="havn-still-title" style={st.input} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={tr("No title")} />
      </div>
      {type === "text" && (
        <div style={{ ...st.section, paddingBottom: 14 }}>
          <label style={st.sectionTitle2} htmlFor="havn-still-text">{tr("Content")}</label>
          <textarea
            id="havn-still-text"
            style={{ ...st.textarea, minHeight: 220 }}
            value={config.content || ""}
            onChange={(e) => upd({ content: e.target.value })}
            placeholder={tr("# Heading\n\nWrite your text here.\n\n- A list\n- **Bold** and [a link](https://example.com)")}
          />
        </div>
      )}
      {type === "image" && (
        <div style={{ ...st.section, paddingBottom: 14 }}>
          <label style={st.sectionTitle2} htmlFor="havn-still-image">{tr("Picture")}</label>
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, padding: "0 16px" }}>
            <button type="button" style={st.addSmallBtn} onClick={() => picker.current.click()}>{own ? tr("Choose another file") : tr("Choose a file")}</button>
            {own && <button type="button" style={st.addSmallBtn} onClick={() => upd({ image_url: undefined })}>{tr("Remove")}</button>}
            <input ref={picker} type="file" accept="image/*" hidden onChange={choose} data-testid="havn-still-file" />
          </div>
          {!own && (
            <input
              id="havn-still-image"
              type="url"
              style={{ ...st.input, marginTop: 8 }}
              value={config.image_url || ""}
              onChange={(e) => upd({ image_url: e.target.value.trim() || undefined })}
              placeholder={tr("or its address: https://...")}
            />
          )}
          {problem && <p role="alert" style={{ margin: "8px 16px 0", fontSize: 12, color: "var(--havn-red)" }}>{problem}</p>}
          <label style={{ ...st.fieldLabel, display: "block", marginTop: 12 }} htmlFor="havn-still-fit">{tr("Size")}</label>
          <select id="havn-still-fit" style={st.select} value={config.fit || "contain"} onChange={(e) => upd({ fit: e.target.value })}>
            <option value="contain">{tr("The whole picture")}</option>
            <option value="cover">{tr("Fill the widget")}</option>
          </select>
        </div>
      )}
    </>
  );
}
