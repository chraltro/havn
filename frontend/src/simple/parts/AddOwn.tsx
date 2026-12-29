import { useRef, useState } from "react";
import { useCopy } from "../context";
import type { StringId } from "../strings";
import Button from "./Button";

const MOST_BYTES = 1024 * 1024;

/** What is wrong with a chosen file, before it is sent. */
export const unfit = (file: File): StringId | null =>
  file.size > MOST_BYTES ? "picture.large" : ["image/png", "image/jpeg"].includes(file.type) ? null : "picture.kind";

export const read = (file: File) =>
  new Promise<string>((done, fail) => {
    const r = new FileReader();
    r.onload = () => done(String(r.result));
    r.onerror = () => fail(r.error);
    r.readAsDataURL(file);
  });

interface Props {
  add: (tile: { text: string } | { picture: string; title: string }) => void;
}

/** A tile with a text or a picture of one's own. */
export default function AddOwn({ add }: Props) {
  const { t } = useCopy();
  const [writing, setWriting] = useState(false);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const pick = async (chosen: File | undefined) => {
    if (!chosen) return;
    setProblem(null);
    const wrong = unfit(chosen);
    if (wrong) return setProblem(t(wrong));
    try {
      add({ picture: await read(chosen), title: "" });
    } catch {
      setProblem(t("picture.wrong"));
    }
  };
  if (writing)
    return (
      <form
        className="sv-tile-write"
        onSubmit={(e) => {
          e.preventDefault();
          if (!text.trim()) return;
          add({ text: text.trim() });
          setText("");
          setWriting(false);
        }}
      >
        <textarea aria-label={t("tile.write")} rows={4} maxLength={5000} autoFocus value={text} onChange={(e) => setText(e.target.value)} />
        <span className="sv-actions">
          <Button small type="submit" disabled={!text.trim()}>
            {t("action.add")}
          </Button>
          <Button small kind="quiet" onClick={() => setWriting(false)}>
            {t("action.cancel")}
          </Button>
        </span>
      </form>
    );
  return (
    <>
      <button type="button" className="sv-textlink" onClick={() => setWriting(true)}>
        {t("tile.write")}
      </button>
      <button type="button" className="sv-textlink" onClick={() => file.current?.click()}>
        {t("tile.picture")}
      </button>
      <input
        ref={file}
        type="file"
        accept="image/png,image/jpeg"
        hidden
        aria-label={t("tile.picture")}
        onChange={(e) => {
          void pick(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {problem && (
        <span className="sv-small" role="alert">
          {problem}
        </span>
      )}
    </>
  );
}
