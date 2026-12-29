import { useMe } from "../../AuthContext";
import { useCopy, useEngineerLink } from "../context";
import Disclosure from "./Disclosure";

/** How a server is made to start things by itself, for somebody who can. */
export function Wake() {
  const { t } = useCopy();
  const engineer = useEngineerLink();
  if (useMe()?.role !== "admin" || !engineer) return null;
  return (
    <Disclosure label={t("auto.wake")}>
      <p className="sv-small">
        {t("auto.wake_how")} <code>havn serve --schedule</code>
      </p>
    </Disclosure>
  );
}

/** That nothing starts by itself here yet, and who can turn it on. `jobs` is for more than numbers. */
export default function Asleep({ jobs }: { jobs?: boolean }) {
  const { t } = useCopy();
  return (
    <div className="sv-asleep">
      <p className="sv-small">{t(jobs ? "auto.asleep" : "auto.asleep_numbers")}</p>
      <Wake />
    </div>
  );
}
