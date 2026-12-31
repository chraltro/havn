import { useCopy } from "../context";
import { when } from "../format";
import type { Source } from "../types";
import Link from "./Link";
import Mark from "./Mark";

/** All the sources in one line. */
export default function SourcesLine({ sources }: { sources: Source[] }) {
  const { locale, t } = useCopy();
  const loaded = sources.filter((s) => s.status === "ok" && s.last_sync_at);
  // The oldest one: nothing here is older than the line says.
  const oldest = loaded.map((s) => s.last_sync_at!).sort((a, b) => Date.parse(a) - Date.parse(b))[0];
  const count = sources.length;
  const next = sources.flatMap((s) => s.often?.next ?? []).sort((a, b) => Date.parse(a) - Date.parse(b))[0];
  return (
    <div className="sv-sources-line">
      <p>
        {oldest && loaded.length === count ? t("home.sources", { count, when: when(locale, oldest) }) : t("home.sources_count", { count })}
        {". "}
        {next && `${t("home.sources_next", { when: when(locale, next) })} `}
        <Link className="sv-textlink" href="/simple/sources">
          {t("home.sources_link")}
        </Link>
      </p>
    </div>
  );
}

/** A source that did not load, or is not the real system, is named in a line of its own. This is never folded away. */
export function SourcesAmiss({ sources }: { sources: Source[] }) {
  const { locale, t } = useCopy();
  if (sources.every((s) => s.status === "ok" && !s.test_server && s.books?.status !== "differs")) return null;
  return (
    <div className="sv-sources-line sv-sources-amiss">
      {sources
        .filter((s) => s.status !== "ok")
        .map((s) => (
          <p key={s.name} className="sv-line">
            <Mark tone={s.status === "failed" ? "fail" : "wait"} />
            <span>{t(s.status === "failed" ? "home.source_failed" : "home.source_never", { source: s.label, when: when(locale, s.last_sync_at) })}</span>
          </p>
        ))}
      {sources
        .filter((s) => s.books?.status === "differs")
        .map((s) => (
          <p key={s.name} className="sv-line">
            <Mark tone="fail" />
            <span>
              {t("home.source_differs", { source: s.label, accounts: s.books!.accounts })}{" "}
              <Link className="sv-textlink" href="/simple/sources">
                {t("books.see")}
              </Link>
            </span>
          </p>
        ))}
      {sources
        .filter((s) => s.test_server)
        .map((s) => (
          <p key={s.name} className="sv-line">
            <Mark tone="warn" />
            <span>{t("home.source_test", { source: s.label })}</span>
          </p>
        ))}
    </div>
  );
}
