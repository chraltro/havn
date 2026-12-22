import { useCopy } from "../context";
import type { Failure } from "../pages/useLoad";
import Delayed from "./Delayed";
import Notice from "./Notice";

/** What a page shows while it has no data: words after a moment, or what went wrong. */
export default function LoadState({ failure, retry }: { failure: Failure | null; retry: () => void }) {
  const { t } = useCopy();
  if (!failure)
    return (
      <Delayed>
        <p className="sv-page" role="status">
          {t("state.loading")}
        </p>
      </Delayed>
    );
  if (failure.kind === "missing") return <Notice title={t("state.missing_title")}>{t("state.missing_text")}</Notice>;
  if (failure.kind === "refused") return <Notice title={t("state.refused_title")}>{failure.message}</Notice>;
  return (
    <Notice title={t("state.load_failed_title")} retry={retry}>
      {t("state.load_failed")}
    </Notice>
  );
}
