"use client";

import { isInstalledExport, MAX_NATIVE_EXPORT_BYTES, saveBlob } from "@/lib/saveBlob";
import { useEffect, useRef, useState } from "react";
import { useLocalMode } from "@/components/layout/LocalModeBoundary";

export default function LocalSupportPage() {
  const local = useLocalMode();
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");

  const running = useRef(false);
  const active = useRef(true);
  useEffect(() => {
    active.current = local;
    return () => { active.current = false; };
  }, [local]);

  async function download() {
    if (!active.current || running.current) return;
    running.current = true;
    setBusy(true);
    setStatus("Preparing your support bundle…");
    try {
      const response = await fetch("/api/local/support-bundle", { cache: "no-store" });
      if (!response.ok) throw new Error();
      const bundle = await response.blob();
      if (!active.current) return;
      const installed = isInstalledExport();
      if (installed && bundle.size > MAX_NATIVE_EXPORT_BYTES) {
        setStatus("This bundle exceeds the 64 MiB desktop export limit.");
        return;
      }
      if (!await saveBlob(bundle, "supymem-support.json", () => active.current)) throw new Error();
      if (active.current) setStatus((installed ? "Saved in Supymem Exports in your home folder." : "Your download has started.") + " Review the bundle before sharing it.");
    } catch {
      if (active.current) setStatus("Could not save your support bundle. Check folder permissions and available disk space, then try again.");
    } finally {
      running.current = false;
      if (active.current) setBusy(false);
    }
  }

  if (!local) return null;
  return <main aria-labelledby="support-title">
    <h1 id="support-title">Your support bundle</h1>
    <p>You can download a summary of recent crashes. It leaves out your keys, logs, and account details. Nothing is uploaded.</p>
    <button type="button" disabled={busy} onClick={() => void download()}>Download support bundle</button>
    <p role="status">{status}</p>
    <a href="/settings/local">Back to Keys and connections</a>
  </main>;
}
