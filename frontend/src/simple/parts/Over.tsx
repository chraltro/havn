import { useCopy } from "../context";
import type { Over as Time } from "../types";

interface Props {
  time: Time | null | undefined;
  pick?: (id: string) => void;
  disabled?: boolean;
}

/** The stretch of time the numbers are of, as large as the words beside it, and the others it can be shown for. */
export default function Over({ time, pick, disabled }: Props) {
  const { t } = useCopy();
  if (!time) return null;
  if (!pick || time.choices.length < 2) return <span className="sv-over">{time.label}</span>;
  return (
    <span className="sv-over sv-over-pick">
      <span aria-hidden="true">{time.label}</span>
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
