"use client";

import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";
import { api } from "@/lib/client";
import styles from "./BrowserDraft.module.css";

type Draft = {
  id: string;
  state: "opening" | "reading" | "drafting" | "checking" | "ready" | "failed" | "closed";
  message: string;
  skipped: string[];
  answers: { label: string; value: string; evidence?: string }[];
};

function outsideDialog(event: React.MouseEvent<HTMLDialogElement>) {
  if (event.target !== event.currentTarget) return false;
  const { left, top, right, bottom } = event.currentTarget.getBoundingClientRect();
  return event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom;
}

function publicLink(value: string) {
  try {
    const url = new URL(value);
    return /^https:\/\//i.test(value) && !url.username && !url.password && !/[?#]/.test(value) &&
      !/^(localhost|127\.|0\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.|\[)/i.test(url.hostname) &&
      url.hostname.includes(".") && !/\.(local|localhost)$/i.test(url.hostname);
  } catch { return false; }
}

function draftError(data: unknown, fallback: string) {
  const error = data as { detail?: unknown; message?: unknown } | null;
  const message = error?.detail ?? error?.message;
  return typeof message === "string" && message.trim() ? message : fallback;
}

function publicFact(value?: string) {
  if (typeof value !== "string" || /\b(?:password|api[_ -]?key|access[_ -]?token|client[_ -]?secret|private key|bearer\s+|sk-[\w-]{12,})\b/i.test(value)) return "";
  return value.trim();
}

export function BrowserDraft({ ventureId, name, currentIdea }: { ventureId: string; name?: string; currentIdea?: string }) {
  const [desktop, setDesktop] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const backdrop = useRef(false);
  const [copy, setCopy] = useState<{ index: number; state: "busy" | "done" | "failed" } | null>(null);
  const [open, setOpen] = useState(false);
  const [editedFacts, setFacts] = useState<string | null>(null);
  const company = publicFact(name);
  const idea = publicFact(currentIdea);
  const facts = editedFacts ?? [company && `Company: ${company}`, idea && `Idea: ${idea}`].filter(Boolean).join("\n").slice(0, 4000);
  const [url, setUrl] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const writing = useRef(false);
  const path = `/api/ventures/${encodeURIComponent(ventureId)}/browser-draft`;
  const active = draft && draft.state !== "failed" && draft.state !== "closed";
  const [pasted, setPasted] = useState(false);
  const [text, setText] = useState("");
  const questions = text.split("\n").map(line => line.trim()).filter(Boolean);
  const invalidQuestions = pasted && (!questions.length || questions.length > 32 || questions.some(q => q.length > 240));
  const address = pasted ? "" : url.trim();
  const invalid = !!address && !publicLink(address);
  const canStart = !active && !checking && !error && !invalid && !invalidQuestions && facts.trim().length >= 8 && facts.length <= 4000;

  useEffect(() => { setDesktop(/^Win/.test(navigator.platform) || (/^Mac/.test(navigator.platform) && (navigator.maxTouchPoints || 0) < 2)); }, []);

  useEffect(() => {
    if (!open || busy || error) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      const result = await api(path, { signal: controller.signal });
      if (controller.signal.aborted || writing.current) return;
      setChecking(false);
      if (!result.ok) {
        setError(draftError(result.data, "Couldn’t check the Chrome window. Check again before starting another draft."));
        return;
      }
      const current = result.data as Draft | null;
      setDraft(current);
      if (current && current.state !== "closed" && current.state !== "failed") {
        timer = window.setTimeout(refresh, current.state === "ready" ? 5000 : 1500);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [open, path, busy, error]);

  useEffect(() => {
    if (copy?.state !== "done") return;
    const timer = window.setTimeout(() => setCopy(null), 2000);
    return () => window.clearTimeout(timer);
  }, [copy]);

  async function copyAnswer(index: number, value: string) {
    setCopy({ index, state: "busy" });
    try {
      await navigator.clipboard.writeText(value);
      setCopy({ index, state: "done" });
    } catch {
      setCopy({ index, state: "failed" });
    }
  }

  async function change(action: "start" | "stop") {
    const stop = action === "stop";
    if (writing.current || (stop ? !active : !canStart)) return;
    if (!stop) setCopy(null);
    writing.current = true;
    setBusy(true);
    setError("");
    try {
      const result = stop && draft
        ? await api(`${path}/${encodeURIComponent(draft.id)}/stop`, { method: "POST" })
        : await api(path, { method: "POST", body: JSON.stringify({ facts: facts.trim(), ...(pasted ? { questions } : { url: address }) }) });
      if (result.ok) setDraft(result.data as Draft);
      else setError(draftError(result.data, stop ? "Couldn’t confirm the draft window closed. Check the window or try again." :
        "Couldn’t confirm the draft started. Check its status before trying again."));
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }

  if (!desktop) return null;
  return <>
    <button className="cos-row" type="button" aria-haspopup="dialog" onClick={() => {
      setChecking(true);
      setError("");
      setCopy(null);
      setOpen(true);
      dialog.current?.showModal();
    }}>Fill a form</button>
    <dialog className={styles.dialog} ref={dialog} aria-labelledby="draft-title" onClose={() => setOpen(false)}
      onPointerDown={event => { backdrop.current = outsideDialog(event); }}
      onClick={event => { if (backdrop.current && outsideDialog(event)) event.currentTarget.close(); }}
      onKeyDown={event => event.stopPropagation()}>
      <header>
        <h2 id="draft-title">Fill a form</h2>
        <button type="button" onClick={() => dialog.current?.close()}>Close</button>
      </header>
      <p role="status">{busy ? (active ? "Closing the window…" : "Starting a draft…") :
        checking ? "Checking for a draft…" : draft?.state === "failed" ? null : draft?.message}</p>
      {!busy && !checking && !error && draft?.state === "failed" && <ErrorNotice source="browser.draft" error={draft.message} />}
      {error && <div><ErrorNotice source="browser.draft" error={error} /><button type="button" onClick={() => {
        setChecking(true);
        setError("");
      }}>Check again</button></div>}
      {active && <div className={styles.actions}>
        <p>Closing this dialog leaves the private copy open. Review the answers here or in Chrome.</p>
        <button type="button" disabled={busy} onClick={() => void change("stop")}>Stop and close window</button>
      </div>}
      {draft && <>
        {!!draft.answers.length && <section><h3>Draft answers</h3>
          <dl>{draft.answers.map(({ label, value, evidence }, index) => <div key={`${draft.id}:${index}`}>
            <dt><span>{label}</span>
              <button type="button" aria-label={`Copy answer for ${label}`} disabled={copy?.state === "busy"}
                onClick={() => void copyAnswer(index, value)}>
                {copy?.index === index && copy.state === "done" ? "Copied" : "Copy"}
              </button>
            </dt>
            <dd>{value}</dd>
            {copy?.index === index && copy.state === "failed" && <dd><ErrorNotice as="span" source="browser.copy" error="Select the answer and use the copy shortcut." /></dd>}
            {evidence && <dd><details><summary>Source</summary>{evidence}</details></dd>}
          </div>)}</dl>
        </section>}
        {!!draft.skipped.length && <p><strong>Skipped</strong> {draft.skipped.join(", ")}</p>}
      </>}
      {!active && !checking && <form onSubmit={event => { event.preventDefault(); void change("start"); }}>
        <p>Charlie drafts in a private Chrome window. Nothing is sent to the form website.</p>
        <label>Public company facts (8 to 4,000 characters)
          <textarea required rows={4} value={facts} disabled={busy} minLength={8} maxLength={4000} onChange={event => setFacts(event.target.value)}
            placeholder="Company name, website and what you do for your customers" />
        </label>
        {pasted ? <label>Application questions
          <textarea aria-label="Application questions" rows={5} value={text} disabled={busy}
            placeholder="One question per line" onChange={event => setText(event.target.value)} />
          <small>Up to 32 questions, 240 characters each.</small>
        </label> : <label>Public form URL (optional)
          <input type="url" value={url} disabled={busy} placeholder="https://…" autoComplete="off"
            aria-invalid={invalid} onChange={event => setUrl(event.target.value)} />
        </label>}
        <button type="button" disabled={busy} onClick={() => setPasted(!pasted)}>
          {pasted ? "Use a link or practice" : "Paste questions"}
        </button>
        {invalid && <ErrorNotice source="browser.url" error="Use a public HTTPS link without login details, a query (?) or a fragment (#). Clear it to practice." />}
        <p>Your vision model receives the facts, questions and a screenshot of the blank draft. Remove private details first.</p>
        <button className={styles.primary} type="submit" disabled={busy || !canStart}>
          {pasted ? "Draft answers" : address ? "Fill private copy" : "Start practice application"}
        </button>
      </form>}
    </dialog>
  </>;
}
