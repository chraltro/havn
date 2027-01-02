import { useCopy } from "../context";
import type { Failure } from "../pages/useLoad";
import Waiting from "../../Waiting";
import Notice from "./Notice";

/** What a page shows while it has no data: an outline after a moment, or what went wrong. */
export default function LoadState({ failure, retry }: { failure: Failure | null; retry: () => void }) {
  const { t, why } = useCopy();
  if (!failure)
    return (
      <div className="sv-page">
        <Waiting label={t("state.loading")} lines={4} />
      </div>
    );
  if (failure.kind === "missing") return <Notice title={t("state.missing_title")}>{t("state.missing_text")}</Notice>;
  if (failure.kind === "refused") {
    // The server's own words for a missing permission name the permission, which says nothing to the reader.
    const plain = /^Permission denied\b/i.test(failure.message) ? t("state.refused_text") : failure.message;
    return <Notice title={t("state.refused_title")}>{plain}</Notice>;
  }
  return (
    <Notice title={t("state.load_failed_title")} retry={retry}>
      {/* Somebody who was answered by a server in trouble has a network that works. */}
      {failure.told ? why(new Error(failure.message)) : t("state.load_failed")}
    </Notice>
  );
}
