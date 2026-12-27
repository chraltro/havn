import "./waiting.css";

/**
 * What stands where something is still on its way: nothing for the first moment, then the outline of a
 * few lines. There are no words to read, only a name for a screen reader.
 */
export default function Waiting({ label = "Loading", lines = 3 }: { label?: string; lines?: number }) {
  return (
    <span className="havn-waiting" role="status" aria-busy="true" aria-label={label}>
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} />
      ))}
    </span>
  );
}
