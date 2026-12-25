import { useEffect, useId, useRef, useState } from "react";
import { useCopy } from "../context";
import { dashboards, type DashboardList } from "../dashboards";
import Button from "./Button";
import Link from "./Link";

interface Props {
  slug: string;
  disabled?: boolean;
  /** What happened, for the line above the bar's buttons. */
  say: (note: React.ReactNode) => void;
}

/** One press puts the answer on the only dashboard there is; with several, a second press chooses. */
export default function AddToDashboard({ slug, disabled, say }: Props) {
  const { locale, t } = useCopy();
  const [list, setList] = useState<DashboardList | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const menu = useId();
  const box = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    let stopped = false;
    dashboards.list(locale).then((got) => !stopped && setList(got), () => {});
    return () => {
      stopped = true;
    };
  }, [locale, slug]);

  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    const outside = (e: Event) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  if (!list?.can.change) return null;

  const done = (id: string, words: string) =>
    say(
      <>
        <span role="status">{words}</span>
        <Link className="sv-textlink" href={`/simple/d/${encodeURIComponent(id)}`}>
          {t("dash.open")}
        </Link>
      </>,
    );
  const put = async (id: string | null) => {
    setOpen(false);
    setBusy(true);
    try {
      const got = id ? await dashboards.add(id, { answer: slug }, locale) : await dashboards.create(t("dash.first_name"), slug, locale);
      done(got.id, t("dash.added", { title: got.title }));
      setList((now) => now && { ...now, dashboards: [...now.dashboards.filter((d) => d.id !== got.id), got] });
    } catch (e) {
      say((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const press = () => {
    const [only, ...more] = list.dashboards;
    if (!only) return put(null);
    if (more.length) return setOpen(!open);
    if (only.answers.includes(slug)) return done(only.id, t("dash.on_it", { title: only.title }));
    return put(only.id);
  };
  const step = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      setOpen(false);
      box.current?.querySelector<HTMLElement>("button")?.focus();
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = [...(box.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? [])];
    const at = items.indexOf(document.activeElement as HTMLElement) + (e.key === "ArrowDown" ? 1 : -1);
    items[(at + items.length) % items.length]?.focus();
  };
  return (
    <span className="sv-menu" ref={box} onKeyDown={open ? step : undefined}>
      <Button
        kind="primary"
        disabled={disabled || busy}
        aria-expanded={list.dashboards.length > 1 ? open : undefined}
        aria-haspopup={list.dashboards.length > 1 ? "menu" : undefined}
        aria-controls={open ? menu : undefined}
        onClick={press}
      >
        {t("dash.add_here")}
      </Button>
      {open && (
        <span className="sv-menu-list" role="menu" id={menu} aria-label={t("dash.add_to")}>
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
