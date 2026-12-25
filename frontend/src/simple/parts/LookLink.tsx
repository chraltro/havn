import { useCopy } from "../context";
import { chooseLook, useLook } from "../look";

/** Dark for those who want it. */
export default function LookLink() {
  const { t } = useCopy();
  const dark = useLook() === "dark";
  return (
    <button type="button" className="sv-textlink" onClick={() => chooseLook(dark ? "light" : "dark")}>
      {t(dark ? "look.light" : "look.dark")}
    </button>
  );
}
