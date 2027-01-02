import { simple } from "../api";
import { InsideContext, useCopy } from "../context";
import { takeBack } from "../later";
import AskBox, { ReadyOnPhone } from "../parts/AskBox";
import Link from "../parts/Link";
import Mark from "../parts/Mark";
import Recent from "../parts/Recent";
import { navigate } from "../route";
import type { Home } from "../types";
import type { Boards } from "./context";
import Sheet from "./Sheet";

/** The question, with what was asked before under it. */
export default function Ask({ asking, home, reread, onClose }: { asking: Boards["asking"]; home: Home | null; reread: () => void; onClose: () => void }) {
  const { t } = useCopy();
  const { ask, recent, ready, starting, problem, waiting } = asking;
  const discard = async (id: string) => {
    await simple.cancel(id).catch(() => null);
    reread();
  };
  const putBack = async (slug: string) => {
    takeBack(`rest ${slug}`);
    await simple.putBack(slug).then(() => navigate(`/simple/a/${encodeURIComponent(slug)}`), reread);
  };
  return (
    <Sheet kind="ask" title={t("boards.ask")} onClose={onClose}>
      <InsideContext.Provider value>
        <AskBox
          ready={ready}
          busy={starting}
          first={home?.recent && !recent.length ? home.claude : undefined}
          waiting={waiting}
          onTakeBack={asking.takeBack}
          lead={!home || home.answers.length || home.first_number ? undefined : t("home.no_answers_text")}
          onAsk={(known) => ask({ ask: known })}
          asked={recent.length > 0}
        >
          {home?.by_hand && (
            <Link className="sv-textlink" href="/simple/figure">
              {t("figure.make")}
            </Link>
          )}
        </AskBox>
        {problem && (
          <p className="sv-line sv-error" role="alert">
            <Mark tone="fail" />
            <span>{problem}</span>
          </p>
        )}
        {recent.length > 0 && (
          <section className="hb-before">
            <h3>{t("recent.title")}</h3>
            <Recent asked={recent} discard={discard} putBack={putBack} />
            <ReadyOnPhone ready={ready} busy={starting || !!waiting} onAsk={(known) => ask({ ask: known })} />
          </section>
        )}
      </InsideContext.Provider>
    </Sheet>
  );
}
