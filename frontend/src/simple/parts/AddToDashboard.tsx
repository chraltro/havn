import { useEffect, useId, useRef, useState } from "react";
import { useCopy } from "../context";
import { dashboards, type DashboardList } from "../dashboards";
import Button from "./Button";
import Link from "./Link";
import { useMenu } from "./useMenu";
import { inWindow } from "../../a11y";

interface Props {
  slug: string;
  disabled?: boolean;
  /** Something else on the page is the next thing to do. */
  quiet?: boolean;
  /** What happened, for the line above the bar's buttons. */
  say: (note: React.ReactNode) => void;
  /** It was asked for in a menu: the choice opens by itself, and this is told when it is made or left. */
  chosen?: () => void;
}

/** Which dashboard the answer goes on is always chosen, or a new one. With none yet there is nothing to choose between. */
export default function AddToDashboard({ slug, disabled, quiet, say, chosen }: Props) {
  const { locale, t, why } = useCopy();
  const [list, setList] = useState<DashboardList | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const menu = useId();
  const { box, onKeyDown } = useMenu(open, setOpen);

  useEffect(() => {
    let stopped = false;
    dashboards.list(locale).then((got) => !stopped && setList(got), () => {});
    return () => {
      stopped = true;
    };
  }, [locale, slug]);

  const asked = useRef(false);
  const left = !!chosen && asked.current && !open && !busy;
  useEffect(() => {
    if (!chosen || !list || asked.current) return;
    asked.current = true;
    if (list.can.change) press();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chosen, list]);
  useEffect(() => {
    if (left) chosen?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [left]);

  const done = (id: string, words: string, undo?: () => void) =>
    say(
      <>
        <span role="status">{words}</span>
        <Link className="sv-textlink" href={`/simple/d/${encodeURIComponent(id)}`}>
          {t("dash.open")}
        </Link>
        {undo && (
          <button type="button" className="sv-textlink" onClick={undo}>
            {t("dash.undo")}
          </button>
        )}
      </>,
    );
  const put = async (id: string | null) => {
    setOpen(false);
    setBusy(true);
    try {
      const placed = id ? await dashboards.add(id, { answer: slug }, locale) : null;
      const got = placed ?? (await dashboards.create(t("dash.first_name"), slug, locale));
      // What was made for it alone goes with it.
      const undo = async () => {
        try {
          await (placed ? dashboards.removeTile(got.id, placed.added, locale) : dashboards.remove(got.id));
          say(<span role="status">{t("dash.taken_off", { title: got.title })}</span>);
          setList(await dashboards.list(locale));
        } catch (e) {
          say(why(e));
        }
      };
      done(got.id, t(id ? "dash.added" : "dash.added_new", { title: got.title }), undo);
      setList((now) => now && { ...now, dashboards: [...now.dashboards.filter((d) => d.id !== got.id), got] });
    } catch (e) {
      say(why(e));
    } finally {
      setBusy(false);
    }
  };
  const press = () => {
    if (!list?.dashboards.length) return put(null);
    setOpen(!open);
  };
  if (!list?.can.change) return null;
  return (
    <span className="sv-menu" ref={box} onKeyDown={onKeyDown}>
      <Button
        kind={quiet ? "secondary" : "primary"}
        disabled={disabled || busy}
        aria-expanded={list.dashboards.length ? open : undefined}
        aria-haspopup={list.dashboards.length ? "menu" : undefined}
        aria-controls={open ? menu : undefined}
        onClick={press}
      >
        {t("dash.add_here")}
      </Button>
      {open && (
        <span ref={inWindow} className="sv-menu-list" role="menu" id={menu} aria-label={t("dash.add_to")}>
          {list.dashboards.map((d) => (
            <button
              key={d.id}
              type="button"
              role="menuitem"
              onClick={() => (d.answers.includes(slug) ? (setOpen(false), done(d.id, t("dash.on_it", { title: d.title }))) : put(d.id))}
            >
              {d.title}
            </button>
          ))}
          <button type="button" role="menuitem" className="sv-menu-new" onClick={() => put(null)}>
            {t("dash.add_new")}
          </button>
        </span>
      )}
    </span>
  );
}
