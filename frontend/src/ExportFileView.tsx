import { useEffect, useState } from "react";
import Waiting from "./Waiting";

export type ViewKind = "pdf" | "image" | "page";

const MEDIA: Record<string, string> = {
  pdf: "application/pdf",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  svg: "image/svg+xml",
};

/** How a file is shown, by its name; null for one that is read as rows or not shown. */
export function viewKind(name: string): ViewKind | null {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "pdf") return "pdf";
  if (ext === "html" || ext === "htm") return "page";
  return ext in MEDIA ? "image" : null;
}

type Loader = () => Promise<Blob>;

interface Props {
  kind: ViewKind;
  /** The file's name, with the ending that says what it is. */
  name: string;
  load: () => Promise<Blob>;
  /** Pictures of a PDF's first pages, where the server could draw them: the loaders, or what finds them. */
  pages?: Loader[] | (() => Promise<Loader[]>);
  words: { loading: string; failed: string; open: string };
}

type Got = { url?: string; text?: string; pages?: string[]; failed?: boolean };

const frame = { width: "100%", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", background: "#fff" } as const;

/**
 * A PDF, a picture or a web page an export made, as it looks.
 *
 * The file is fetched as the signed-in user and given the type its name says, whatever the server
 * calls it. A web page is drawn in a frame where no script runs and nothing is the app's own,
 * and a drawing is shown as a picture, which runs none either.
 */
export default function ExportFileView({ kind, name, load, pages, words }: Props) {
  const [got, setGot] = useState<Got | null>(null);
  useEffect(() => {
    let live = true;
    const made: string[] = [];
    const address = (blob: Blob, type: string) => {
      const url = URL.createObjectURL(new Blob([blob], { type }));
      made.push(url);
      return url;
    };
    (async () => {
      try {
        const ext = name.split(".").pop()?.toLowerCase() ?? "";
        const next: Got = {};
        if (kind === "page") {
          next.text = await (await load()).text();
        } else {
          next.url = address(await load(), kind === "pdf" ? MEDIA.pdf : (MEDIA[ext] ?? "application/octet-stream"));
          if (kind === "pdf" && pages) {
            // No pictures is no failure: the PDF is then shown by the browser itself.
            const loaders = await (typeof pages === "function" ? pages().catch(() => []) : pages);
            const drawn = await Promise.allSettled(loaders.map((page) => page()));
            next.pages = [];
            for (const page of drawn) {
              if (page.status !== "fulfilled") break;
              next.pages.push(address(page.value, MEDIA.png));
            }
          }
        }
        if (live) setGot(next);
      } catch {
        if (live) setGot({ failed: true });
      }
    })();
    return () => {
      live = false;
      for (const url of made) URL.revokeObjectURL(url);
    };
    // The file is named by `name`; the loaders are made anew on every render of the page around it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, name]);

  if (!got) return <Waiting label={words.loading} />;
  if (got.failed) return <p role="alert">{words.failed}</p>;
  if (kind === "image") return <img src={got.url} alt={name} style={{ ...frame, width: "auto", maxWidth: "100%", height: "auto", display: "block" }} />;
  if (kind === "page")
    return <iframe title={name} sandbox="" srcDoc={got.text} style={{ ...frame, height: "min(70vh, 560px)", display: "block" }} />;
  return (
    <div data-fileview="pdf">
      {got.pages?.length ? (
        got.pages.map((src, i) => <img key={src} src={src} alt={`${name}, ${i + 1}`} style={{ ...frame, height: "auto", display: "block", marginBottom: 8 }} />)
      ) : (
        <iframe title={name} src={`${got.url}#toolbar=0&view=FitH`} style={{ ...frame, height: "min(75vh, 720px)", display: "block" }} />
      )}
      <p style={{ marginTop: 8 }}>
        <a href={got.url} target="_blank" rel="noreferrer" className="sv-textlink">
          {words.open}
        </a>
      </p>
    </div>
  );
}
