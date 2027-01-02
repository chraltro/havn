import { useCopy } from "../context";

/**
 * Where a board is on its way: fields of about the size they will have, there at once. They are quiet enough to be gone
 * again without anybody having seen them, and the page does not go empty between two things that are waited for.
 */
export default function Outline() {
  const { t } = useCopy();
  return (
    <div className="hb-outline" role="status" aria-busy="true" aria-label={t("state.loading")}>
      <i />
      <i />
      <i />
    </div>
  );
}
