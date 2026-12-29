import { useEffect, useState } from "react";
import { useCopy } from "../context";
import { dashboards } from "../dashboards";
import ActionBar from "./ActionBar";
import Button from "./Button";
import Deleting from "./Deleting";

interface Props {
  id: string;
  /** Which one it is, where the page shows several. */
  title?: string;
  keep: () => void;
  gone: () => void;
  failed: (e: unknown) => void;
}

/** The question before a dashboard is deleted: what goes with it, and which answers can go too. */
export default function DeleteBoard({ id, title, keep, gone, failed }: Props) {
  const { t } = useCopy();
  const [alone, setAlone] = useState<string[]>([]);
  const [all, setAll] = useState(false);
  useEffect(() => {
    setAll(false);
    dashboards.onlyHere(id).then(
      (got) => setAlone(got.answers),
      () => setAlone([]),
    );
  }, [id]);
  const remove = () => dashboards.remove(id, all).then(gone, failed);
  return (
    <ActionBar
      left={
        <Deleting
          text={[title && `${title}.`, t(alone.length ? "dash.delete_short" : "dash.delete_ask")].filter(Boolean).join(" ")}
          more={!!alone.length && t(alone.length === 1 ? "dash.delete_answer" : "dash.delete_answers", { count: alone.length, names: alone[0] })}
          about={alone.join(", ")}
          on={all}
          change={setAll}
        />
      }
    >
      <Button key="keep" autoFocus onClick={keep}>
        {t("action.keep")}
      </Button>
      <Button kind="danger" onClick={remove}>
        {t("dash.delete")}
      </Button>
    </ActionBar>
  );
}
