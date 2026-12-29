import { useCopy } from "../context";
import { beforeTime, midTime } from "../format";
import type { Over as Time } from "../types";

interface Props {
  time: Time | null | undefined;
  pick?: (id: string) => void;
  disabled?: boolean;
}

/** The stretch of time the numbers are of, written as a part of the name before it, and the others it can be shown for. */
export default function Over({ time, pick, disabled }: Props) {
  const { t } = useCopy();
  if (!time) return null;
  if (!pick || time.choices.length < 2) return <span className="sv-over">{midTime(time.label)}</span>;
  return (
    <span className="sv-over sv-over-pick">
      <span aria-hidden="true">{midTime(time.label)}</span>
      <select aria-label={t("over.pick")} value={time.id} disabled={disabled} onChange={(e) => pick(e.target.value)}>
        {time.choices.map((c) => (
          <option key={c.id} value={c.id}>
            {c.label}
          </option>
        ))}
      </select>
    </span>
  );
}

/** A name and the stretch of time in one sentence: "Heiser med flest stopp i år". A question keeps its mark at the end. */
export function WithTime({ name, ...over }: Props & { name: string }) {
  if (!over.time) return name;
  const asks = name.endsWith("?");
  return (
    <>
      {asks ? name.slice(0, -1) : name}
      {beforeTime(over.time.label)}
      <Over {...over} />
      {asks && "?"}
    </>
  );
}
