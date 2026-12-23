"use client";

import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";
import { api } from "@/lib/client";
import styles from "./BrowserDraft.module.css";

type Draft = {
  id: string;
  state: "opening" | "waiting" | "reading" | "questions" | "drafting" | "review" | "checking" | "ready" | "failed" | "closed";
  message: string;
  site?: string;
  review_id?: string;
  questions?: string[];
  facts?: string;
  notes?: { review_id: string; count: number; missing: number; message: string } | null;
  skipped: string[];
  answers: { label: string; value: string; evidence?: string }[];
};

const pending = {
  start: "Opening Chrome…", inspect: "Checking blank fields…", draft: "Drafting answers…",
  fill: "Filling and checking answers…", save: "Saving checked answers in TextEdit…", stop: "Closing the window…",
};
type Action = keyof typeof pending;

function readDraft(path: string, signal: AbortSignal) {
  // A new review must not join an earlier request still reading the previous page.
  return api(path, { cache: "no-store", signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]) });
}

function outsideDialog(event: React.MouseEvent<HTMLDialogElement>) {
  if (event.target !== event.currentTarget) return false;
  const { left, top, right, bottom } = event.currentTarget.getBoundingClientRect();
  return event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom;
}

function publicLink(value: string) {
  try {
    const url = new URL(value);
    return /^https:\/\//i.test(value) && !url.username && !url.password && !url.port && value.length <= 2048 && !/[?#\\\s]/.test(value) &&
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
  const [action, setAction] = useState<Action | null>(null);
  const busy = action !== null;
  const writing = useRef<{action: Action; controller: AbortController} | null>(null);
  const [notice, setNotice] = useState("");
  const [onSite, setOnSite] = useState(false);
  const [omitted, setOmitted] = useState<number[]>([]);
  const [approved, setApproved] = useState(false);
  const latest = useRef<Draft | null>(null);
  const path = `/api/ventures/${encodeURIComponent(ventureId)}/browser-draft`;
  const active = draft && draft.state !== "failed" && draft.state !== "closed";
  const [pasted, setPasted] = useState(false);
  const [text, setText] = useState("");
  const questions = text.split("\n").map(line => line.trim()).filter(Boolean);
  const invalidQuestions = pasted && (!questions.length || questions.length > 32 || questions.some(q => q.length > 240));
  const address = pasted ? "" : url.trim();
  const invalid = !!address && !publicLink(address);
  const sensitive = !!facts.trim() && !publicFact(facts);
  const canStart = !active && !checking && !error && !invalid && !invalidQuestions && !sensitive && facts.trim().length >= 8 && facts.length <= 4000;
  const guided = !!address && !invalid && onSite;
  const site = active && draft?.site && publicLink(draft.site) ? new URL(draft.site).origin : "";
  const choosing = !!site && draft?.state === "questions";
  const reviewing = !!site && draft?.state === "review";
  const inspecting = !!site && (choosing || reviewing || draft?.state === "waiting" || draft?.state === "ready");
  const notes = site && draft?.notes?.review_id && draft.notes.count > 0 && /^Mac/.test(navigator.platform)
    && (draft.state === "ready" || draft.state === "waiting") ? draft.notes : null;
  const noteCount = notes && [
    `${notes.count} checked answer${notes.count === 1 ? "" : "s"} across this form`,
    notes.missing ? `${notes.missing} unanswered` : "",
  ].filter(Boolean).join(" · ");
  const labels = choosing ? draft.questions || [] : reviewing ? draft.answers.map(answer => answer.label) : [];
  const selected = labels.map((_, index) => index).filter(index => !omitted.includes(index));
  const count = `${selected.length} answer${selected.length === 1 ? "" : "s"}`;
  const canChoose = !!draft?.review_id && selected.length > 0 && (reviewing ? approved : choosing && !!draft.facts);
  const progress = action ? pending[action] : checking ? "Checking for a draft…" :
    draft && ["opening", "reading", "drafting", "checking"].includes(draft.state) ? draft.message : "";

  function receive(next: Draft | null) {
    // Identical status polls keep the selection. Any new review needs fresh consent.
    if (JSON.stringify(latest.current) === JSON.stringify(next)) return;
    latest.current = next;
    setApproved(false);
    setOmitted([]);
    setCopy(null);
    setNotice("");
    dialog.current?.scrollTo(0, 0);
    setDraft(next);
  }

  useEffect(() => { setDesktop(/^Win/.test(navigator.platform) || (/^Mac/.test(navigator.platform) && (navigator.maxTouchPoints || 0) < 2)); }, []);

  useEffect(() => {
    if (!open || busy || error) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      const previous = latest.current;
      const result = await readDraft(path, controller.signal);
      if (controller.signal.aborted || writing.current || previous !== latest.current) return;
      setChecking(false);
      if (!result.ok) {
        setError(draftError(result.data, "Couldn’t check the Chrome window. Check again before starting another draft."));
        return;
      }
      const current = result.data as Draft | null;
      receive(current);
      if (current && current.state !== "closed" && current.state !== "failed") {
        timer = window.setTimeout(refresh, ["waiting", "questions", "review", "ready"].includes(current.state) ? 5000 : 1500);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [open, path, busy, error, draft?.id, draft?.state]);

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

  async function change(next: Action) {
    const stop = next === "stop";
    if (draft !== latest.current || writing.current?.action === "stop") return;
    if (!stop && (writing.current || checking || error)) return;
    let target = path;
    let body: string | undefined;
    if (next === "start") {
      if (!canStart) return;
      body = JSON.stringify({facts: facts.trim(), ...(pasted ? {questions} : {url: address}), ...(guided ? {on_site: true} : {})});
    } else {
      if (!active || !draft || (next === "inspect" && !inspecting)) return;
      target += `/${encodeURIComponent(draft.id)}/${next}`;
      if (next === "draft" || next === "fill") {
        if (!canChoose || (next === "draft" ? !choosing : !reviewing)) return;
        body = JSON.stringify({review_id: draft.review_id, selected});
      } else if (next === "save") {
        if (!notes || notes.message) return;
        body = JSON.stringify({review_id: notes.review_id});
      }
    }
    // Stop owns the window even if a previous operation completes late.
    writing.current?.controller.abort();
    const controller = new AbortController();
    writing.current = {action: next, controller};
    setAction(next);
    setApproved(false);
    setCopy(null);
    setError("");
    setNotice("");
    try {
      const result = await api(target, { method: "POST", body, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (result.ok) {
        receive(result.data as Draft);
        setOnSite(false);
      } else if (result.status === 409 || (result.status === 404 && draft?.site)) {
        // A stale approval must never be replayed against a different page.
        const fresh = await readDraft(path, controller.signal);
        if (controller.signal.aborted) return;
        if (fresh.ok) {
          receive(fresh.data as Draft | null);
          setNotice(draftError(result.data, "The form changed. Check the current step before continuing."));
        } else setError("Couldn’t reload the form. Check again before continuing.");
      } else setError(draftError(result.data, stop ? "Couldn’t confirm the window closed. Check again or stop it in Chrome." :
        "Couldn’t confirm this step. Check the window before continuing."));
    } finally {
      if (!controller.signal.aborted) {
        writing.current = null;
        setChecking(false);
        setAction(null);
      }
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
    <dialog className={styles.dialog} ref={dialog} aria-labelledby="draft-title" onClose={() => {
      setOpen(false);
      setApproved(false);
      setOnSite(false);
    }}
      onPointerDown={event => { backdrop.current = outsideDialog(event); }}
      onClick={event => { if (backdrop.current && outsideDialog(event)) event.currentTarget.close(); }}
      onKeyDown={event => event.stopPropagation()}>
      <header>
        <h2 id="draft-title">Fill a form</h2>
        <button type="button" onClick={() => dialog.current?.close()}>Close</button>
      </header>
      {site && <div className={styles.origin}><span>Original form</span><bdi>{site}</bdi></div>}
      {!active && progress && <div role="status"><p>{progress}</p><progress aria-label="Form progress" /></div>}
      {!progress && !choosing && !reviewing && draft?.state !== "failed" && <p role="status">{draft?.message}</p>}
      {notice && <p role="status">{notice}</p>}
      {!busy && !checking && !error && draft?.state === "failed" && <ErrorNotice source="browser.draft" error={draft.message} />}
      {error && <div><ErrorNotice source="browser.draft" error={error} /><button type="button" onClick={() => {
        setChecking(true);
        setApproved(false);
        setError("");
      }}>Check again</button></div>}
      {site && draft && !checking && !error && <>
        {notes?.message && <p role="status">{notes.message}</p>}
        {draft.state === "waiting" && <p>Charlie waits for you to choose Inspect questions before reading any blank field labels.</p>}
        {choosing && <>
          <h3>Choose questions</h3>
          <p>These labels are still on this computer. Your model gets the selected questions and public facts.
            Screenshots and sign-in details stay out of the model.</p>
          {draft.facts && <details><summary>Review public facts</summary><p className={styles.value}>{draft.facts}</p></details>}
        </>}
        {reviewing && <h3>Review answers</h3>}
        {(choosing || reviewing) && <div className={styles.choices}>
          {labels.map((label, index) => {
            const answer = reviewing ? draft.answers[index] : undefined;
            return <label className={styles.pick} key={index}>
              <input type="checkbox" checked={!omitted.includes(index)} aria-label={label} disabled={busy}
                onChange={event => {
                  setApproved(false);
                  setOmitted(event.target.checked ? omitted.filter(i => i !== index) : [...omitted, index]);
                }} />
              <span>{label}
                {answer && <span className={styles.value}>{answer.value}</span>}
                {answer?.evidence && <small>From your facts <q>{answer.evidence}</q></small>}
              </span>
            </label>;
          })}
        </div>}
        {reviewing && <>
          <p>The site may save edits immediately. Charlie never clicks Submit.</p>
          <label className={styles.pick}>
            <input type="checkbox" checked={approved} disabled={busy || !selected.length}
              aria-label={`I approve filling ${count} on ${site}`} onChange={event => setApproved(event.target.checked)} />
            <span>I approve filling {count} on <bdi>{site}</bdi></span>
          </label>
        </>}
      </>}
      {draft && (!draft.site || (!checking && !error)) && <>
        {!!draft.answers.length && (!draft.site || draft.state === "ready") && <section>
          <h3>{site ? "Verified on the site" : "Draft answers"}</h3>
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
      {site && draft?.state === "ready" && <p>Open the next page in Chrome to keep filling. You handle submission there.</p>}
      {notes && !notes.message && !checking && !error && <>
        <p>{noteCount}</p>
        <button type="button" disabled={busy} onClick={() => void change("save")}>Save checked answers in TextEdit</button>
      </>}
      {inspecting && !checking && !error && <div className={styles.actions}>
        <button type="button" className={choosing || reviewing ? undefined : styles.primary} disabled={busy}
          onClick={() => void change("inspect")}>{draft?.state === "ready" ? "Inspect next page" :
            draft?.state === "waiting" ? "Inspect questions" : "Inspect again"}</button>
        {(choosing || reviewing) && <button type="button" className={styles.primary} disabled={busy || !canChoose}
          onClick={() => void change(choosing ? "draft" : "fill")}>{`${choosing ? "Draft" : "Fill"} ${count}`}</button>}
      </div>}
      {active && <div className={styles.stop}>
        {progress ? <div role="status"><p>{progress}</p><progress aria-label="Form progress" /></div> :
          <p>{draft?.site ? "Closing this dialog keeps Chrome open." :
          "Closing this dialog leaves the private copy open. Review the answers here or in Chrome."}</p>
        }
        <button type="button" disabled={action === "stop"} onClick={() => void change("stop")}>Stop and close window</button>
      </div>}
      {!active && !checking && <form onSubmit={event => { event.preventDefault(); void change("start"); }}>
        <p>{guided ? "Sign in yourself in a temporary Chrome window. You choose which questions to share and which answers to fill." :
          "Charlie fills a private copy in Chrome. No answers go to the website."}</p>
        <label>Public company facts (8 to 4,000 characters)
          <textarea required rows={4} value={facts} disabled={busy} minLength={8} maxLength={4000} onChange={event => setFacts(event.target.value)}
            placeholder="Company name, website and what you do for your customers" />
        </label>
        {sensitive && <ErrorNotice source="browser.draft" error="Remove credentials from the public facts before continuing." />}
        {pasted ? <label>Application questions
          <textarea aria-label="Application questions" rows={5} value={text} disabled={busy}
            placeholder="One question per line" onChange={event => setText(event.target.value)} />
          <small>Up to 32 questions, 240 characters each.</small>
        </label> : <label>Public form URL (optional)
          <input type="url" value={url} disabled={busy} placeholder="https://…" autoComplete="off"
            aria-invalid={invalid} onChange={event => {setUrl(event.target.value); setOnSite(false);}} />
        </label>}
        {address && !invalid && <label className={styles.pick}>
          <input type="checkbox" aria-label="Use the original form" checked={onSite} disabled={busy}
            onChange={event => setOnSite(event.target.checked)} />
          <span>Use the original form <small>{new URL(address).origin}</small></span>
        </label>}
        <button type="button" disabled={busy} onClick={() => {setPasted(!pasted); setOnSite(false);}}>
          {pasted ? "Use a link or practice" : "Paste questions"}
        </button>
        {invalid && <ErrorNotice source="browser.url" error="Use a public HTTPS link without login details, a query (?) or a fragment (#). Clear it to practice." />}
        <p>{guided ? "Charlie waits for your permission to inspect blank questions. Only public facts and selected questions go to your model." :
          "Your vision model receives the facts, questions and a screenshot of the blank draft. Remove private details first."}</p>
        <button className={styles.primary} type="submit" disabled={busy || !canStart}>
          {guided ? "Open guided form" : pasted ? "Draft answers" : address ? "Fill private copy" : "Start practice application"}
        </button>
      </form>}
    </dialog>
  </>;
}
