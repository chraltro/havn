const PLAIN: Record<string, string> = { æ: "ae", ø: "o", å: "a", Æ: "Ae", Ø: "O", Å: "A" };

/** `title` as a file is called, with its own letters and without the signs a file system refuses. */
export function fileName(title: string, ending = "csv"): string {
  const name = title
    .normalize("NFC")
    .replace(/[^\p{L}\p{N}_ .,-]+/gu, " ")
    .replace(/\s+/g, " ")
    .replace(/ (?=[.,])/g, "")
    .replace(/^[ .,]+/, "")
    .slice(0, 120)
    .replace(/[ .,]+$/, "");
  return `${name || "havn"}.${ending}`;
}

/** A table name SQL takes as it stands: `2024 kjøp.csv` is _2024_kjop. */
export function tableName(file: string): string {
  const name = file
    .replace(/\.[^.]*$/, "")
    .replace(/[æøåÆØÅ]/g, (c) => PLAIN[c])
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase();
  return /^[a-z]/.test(name) ? name : `_${name || "file"}`;
}

export function saveFile(name: string, data: BlobPart, type = "text/csv;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The values as they are, with the mark in front that tells Excel the letters are UTF-8. */
export function csvText(columns: unknown[], rows: unknown[][]): string {
  const field = (v: unknown) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return "\uFEFF" + [columns, ...rows].map((r) => r.map(field).join(",")).join("\r\n") + "\r\n";
}
