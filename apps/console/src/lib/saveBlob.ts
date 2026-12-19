import { desktopInvoke, isDesktopShell } from "./desktop.ts";
import { isLocalConsole } from "./localMode.ts";
import { encode } from "./nativeTransport.ts";

export const MAX_NATIVE_EXPORT_BYTES = 64 * 1024 * 1024;
export const isInstalledExport = () => isLocalConsole() && isDesktopShell();

function exportName(filename: string) {
  const dot = filename.lastIndexOf(".");
  if (dot < 0) return "";
  const stem = filename.slice(0, dot).replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 140).replace(/^[-_]+|[-_]+$/g, "");
  return (stem || "Supymem") + filename.slice(dot);
}

export async function saveBlob(blob: Blob, filename: string, current = () => true): Promise<boolean> {
  const installed = isInstalledExport();
  let preparedURL: string | null = null, handedOff = false;
  try {
    if (!current()) return false;
    if (installed) {
      if (!blob.size || blob.size > MAX_NATIVE_EXPORT_BYTES) return false;
      const bytes = new Uint8Array(await blob.arrayBuffer());
      if (!current()) return false;
      const saved = await desktopInvoke<string>("save_local_export", { filename: exportName(filename), content: encode(bytes, MAX_NATIVE_EXPORT_BYTES) });
      if (!current() || !saved || typeof saved !== "string") return false;
      await desktopInvoke("reveal_in_file_manager", { path: saved });
      return true;
    }
    const url = URL.createObjectURL(blob);
    preparedURL = url;
    if (!current()) return false;
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    if (!current()) return false;
    a.click();
    handedOff = true;
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return true;
  } catch {
    return false;
  } finally {
    if (preparedURL && !handedOff) {
      try { URL.revokeObjectURL(preparedURL); } catch { /* Cleanup cannot authorize a retired download. */ }
    }
  }
}
