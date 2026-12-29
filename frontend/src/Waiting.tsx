import "./waiting.css";

/**
 * What stands where something is still on its way: nothing for the first moment, then the outline of a
 * few lines. A wait of some seconds says for what, in `label`; a screen reader is told at once.
 */
export default function Waiting({ label = "", lines = 3 }: { label?: string; lines?: number }) {
  return (
    <span className="havn-waiting" role="status" aria-busy="true" aria-label={label || "Loading"}>
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} />
      ))}
      {label && (
        <small className="havn-waiting-for" aria-hidden="true">
          {label}
        </small>
      )}
    </span>
  );
}
