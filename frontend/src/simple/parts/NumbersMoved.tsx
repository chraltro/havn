import Disclosure from "./Disclosure";

/** Which numbers are others than before, folded together when there are many. */
export default function NumbersMoved({ label, said }: { label: string; said: string[] }) {
  const list = (
    <ul className="sv-moved sv-small">
      {said.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ul>
  );
  return said.length > 3 ? (
    <Disclosure label={`${label} (${said.length})`}>{list}</Disclosure>
  ) : (
    <div className="sv-noprint">
      <p className="sv-small">{label}</p>
      {list}
    </div>
  );
}
