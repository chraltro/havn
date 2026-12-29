import { useMemo } from "react";
import { qrCode } from "../qr";

/** Black on white in every theme, with the empty edge a camera needs. */
export default function QrCode({ text, label }: { text: string; label: string }) {
  const [size, path] = useMemo(() => {
    const code = qrCode(text);
    return [code?.length ?? 0, code?.flatMap((row, y) => row.flatMap((on, x) => (on ? [`M${x + 4} ${y + 4}h1v1h-1z`] : []))).join("") ?? ""];
  }, [text]);
  if (!size) return null;
  return (
    <svg className="sv-qr" role="img" aria-label={label} viewBox={`0 0 ${size + 8} ${size + 8}`} shapeRendering="crispEdges">
      <rect width="100%" height="100%" fill="#ffffff" />
      <path d={path} fill="#000000" />
    </svg>
  );
}
