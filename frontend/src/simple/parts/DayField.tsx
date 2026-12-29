import type { ComponentProps } from "react";
import { periodText } from "../../charts/format";
import { useCopy } from "../context";

type Props = Omit<ComponentProps<"input">, "type" | "value" | "onChange"> & { label: string; value: string; onChange: (day: string) => void };

/**
 * A date to choose, written as dates are on the rest of the page. The browser writes it by the device's own language,
 * so its writing is shown only while somebody types in it.
 */
export default function DayField({ label, value, onChange, ...rest }: Props) {
  const { locale } = useCopy();
  return (
    <label>
      {label}
      <span className="sv-day">
        <input {...rest} aria-label={label} type="date" required value={value} data-has={value ? "" : undefined} onChange={(e) => onChange(e.target.value)} />
        {value && <span aria-hidden="true">{periodText(locale, value, "day")}</span>}
      </span>
    </label>
  );
}
