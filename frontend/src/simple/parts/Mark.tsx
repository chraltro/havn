/** The status square. Always followed by words, so it is hidden from screen readers. */
export default function Mark({ tone }: { tone: "pass" | "warn" | "fail" | "wait" | "run" }) {
  return <span className={`sv-mark sv-mark-${tone}`} aria-hidden="true" />;
}
