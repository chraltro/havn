import React from "react";
import { styles } from "./styles";

export function ZoomControls({ canvasRef, scale, setScale, offsetX, setOffsetX, offsetY, setOffsetY, fitToView }) {
  return (
    <div className="havn-dag-zoom" style={styles.zoomControls}>
      <button
        onClick={() => {
          const newScale = Math.min(3.0, scale * 1.2);
          const canvas = canvasRef.current;
          if (canvas) {
            const cw = canvas.parentElement.clientWidth / 2;
            const ch = canvas.parentElement.clientHeight / 2;
            const ratio = newScale / scale;
            setOffsetX(cw - (cw - offsetX) * ratio);
            setOffsetY(ch - (ch - offsetY) * ratio);
          }
          setScale(newScale);
        }}
        style={styles.zoomBtn}
        title="Zoom in"
      >+</button>
      <button
        onClick={() => {
          const newScale = Math.max(0.2, scale / 1.2);
          const canvas = canvasRef.current;
          if (canvas) {
            const cw = canvas.parentElement.clientWidth / 2;
            const ch = canvas.parentElement.clientHeight / 2;
            const ratio = newScale / scale;
            setOffsetX(cw - (cw - offsetX) * ratio);
            setOffsetY(ch - (ch - offsetY) * ratio);
          }
          setScale(newScale);
        }}
        style={styles.zoomBtn}
        title="Zoom out"
      >-</button>
      <button
        onClick={fitToView}
        style={{ ...styles.zoomBtn, fontSize: 10, letterSpacing: "0.02em" }}
        title="Fit to view"
      >Fit</button>
      <span style={styles.zoomPct}>{Math.round(scale * 100)}%</span>
    </div>
  );
}
