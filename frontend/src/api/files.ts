import { LONG_TIMEOUT_MS, parseErrorResponse, request, signedFetch } from "./request";
import type { FileContent, FileEntry, FileVersion } from "./types/files";

export const files = {
  // Files
  listFiles: () => request<FileEntry[]>("/files"),
  readFile: (path: string) => request<FileContent>(`/files/${path}`),
  /**
   * `expectedHash`: the `file_hash` the edited content started from. The
   * server answers 409 when the file on disk has changed since (another tab,
   * an agent, git, a rename), and the thrown error has `conflict: true`.
   * `createOnly`: 409 when the file already exists, for "new file" flows.
   */
  saveFile: async (
    path: string,
    content: string,
    opts: { expectedHash?: string | null; createOnly?: boolean } = {},
  ) => {
    try {
      return await request<{ path: string; status: string; file_hash: string }>(`/files/${path}`, {
        method: "PUT",
        body: JSON.stringify({
          content,
          ...(opts.expectedHash ? { expected_hash: opts.expectedHash } : {}),
          ...(opts.createOnly ? { create_only: true } : {}),
        }),
      });
    } catch (e) {
      if (e instanceof Error && (e as Error & { status?: number }).status === 409) {
        (e as Error & { conflict?: boolean }).conflict = true;
      }
      throw e;
    }
  },
  /** Earlier versions of a file, newest first: each save from the page, and the commits that changed it. */
  listFileVersions: (path: string) =>
    request<{ path: string; versions: FileVersion[]; keeps: number }>(`/file-versions?path=${encodeURIComponent(path)}`),
  readFileVersion: (path: string, id: string) =>
    request<{ path: string; id: string; content: string; language: string }>(`/file-versions/${id}?path=${encodeURIComponent(path)}`),
  deleteFile: (path: string, dropObject: boolean = false) =>
    request(`/files/${path}${dropObject ? "?drop_object=true" : ""}`, { method: "DELETE" }),
  moveFile: (source: string, destination: string) =>
    request(`/files/${source}/move`, { method: "POST", body: JSON.stringify({ destination }) }),

  // Upload
  uploadFile: async (file: File) => {
    const formData = new FormData();
    formData.append("file", file);

    const timeoutController = new AbortController();
    const timeoutId = setTimeout(() => timeoutController.abort(), LONG_TIMEOUT_MS);

    try {
      const res = await signedFetch("/upload", { method: "POST", body: formData, signal: timeoutController.signal });
      clearTimeout(timeoutId);
      if (!res.ok) {
        const msg = await parseErrorResponse(res, "/upload");
        throw new Error(msg);
      }
      return res.json();
    } catch (err: unknown) {
      clearTimeout(timeoutId);
      const error = err as Error;
      if (error.name === "AbortError") {
        throw new Error(`Request timed out after ${LONG_TIMEOUT_MS / 1000} seconds`);
      }
      if (error instanceof TypeError) {
        throw new Error("Network error: Unable to reach the server. Check that havn is running.");
      }
      throw error;
    }
  },
};
