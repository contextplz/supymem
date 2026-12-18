"use client";

import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";
import { api } from "@/lib/client";
import { isDesktopShell } from "@/lib/desktop";
import styles from "./ChatDock.module.css";

type State = { phase: "closed" | "editing" | "busy" } | { phase: "done" | "error"; message: string };

export function MacDocumentAction({ ventureId, messageId, text, disabled }: {
  ventureId: string; messageId: string; text: string; disabled: boolean;
}) {
  const [state, setState] = useState<State>({ phase: "closed" });
  const [instruction, setInstruction] = useState("");
  const pending = useRef(false);
  if (!messageId.startsWith("msg_") || !isDesktopShell() || typeof navigator === "undefined"
      || !/^Mac/.test(navigator.platform) || navigator.maxTouchPoints > 1 || text.length > 32000
      || (text.trim().length < 180 && !/^```csv\s*$/im.test(text) && !/^[^\n,]+,.*\n[^\n,]+,.+/m.test(text))) return null;

  const busy = state.phase === "busy";
  const ghost = `${styles.actionLink} ${styles.actionGhost}`;
  if (state.phase === "closed") return <div className={styles.actions}>
    <button type="button" className={ghost} disabled={disabled} onClick={() => setState({ phase: "editing" })}>Use on Mac</button>
  </div>;
  if (state.phase === "done") return <p role="status">{state.message}</p>;

  async function create() {
    if (disabled || busy || pending.current || instruction.length > 1500) return;
    pending.current = true;
    setState({ phase: "busy" });
    const fallback = "I couldn’t confirm the document opened. Check your Mac before trying again.";
    try {
      const result = await api(`/api/ventures/${encodeURIComponent(ventureId)}/desktop-documents`, {
        method: "POST", body: JSON.stringify({ message_id: messageId, instruction: instruction.trim() }),
      });
      const data = result.data as { message?: unknown; detail?: unknown } | null;
      const message = data?.message;
      if (result.ok && typeof message === "string" && message.trim()) setState({ phase: "done", message });
      else setState({ phase: "error", message: typeof data?.detail === "string" && data.detail.trim() ? data.detail : fallback });
    } catch {
      setState({ phase: "error", message: fallback });
    } finally {
      pending.current = false;
    }
  }

  return <form className={styles.macDocument} onSubmit={event => { event.preventDefault(); void create(); }}>
    <label>What should Charlie make from this reply?
      <textarea rows={2} maxLength={1500} value={instruction} disabled={busy || disabled}
        onChange={event => setInstruction(event.target.value)} placeholder="Prepare a follow-up tracker in Numbers" />
    </label>
    <span>Leave blank for Charlie to choose Numbers, Pages or TextEdit.</span>
    <ErrorNotice source="chat.mac_document" error={state.phase === "error" ? state.message : null} />
    <div className={styles.actions}>
      <button type="submit" className={`${styles.actionLink} ${styles.actionPrimary}`} disabled={busy || disabled}>
        {busy ? "Preparing document…" : "Create document"}
      </button>
      <button type="button" className={ghost} disabled={busy} onClick={() => setState({ phase: "closed" })}>Cancel</button>
    </div>
  </form>;
}
