"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ensureSession, verifiedSessionEpoch, verifiedSessionSubject } from "@/lib/client";
import { watchActivity } from "@/lib/activityRefresh";
import { draftStorage } from "@/lib/chatComposer";
import { isLocalConsole } from "@/lib/localMode";
import { ChatAnchor } from "@/components/chat/ChatLink";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";
import { clearTrialEntry, loadTrialEntry, proposal, readCriteria, readTrial, readable, saveTrialEntry, trialKey,
  verdict, type AppChoice, type Criteria, type Pilot, type TrialEntry } from "./pilot";
import styles from "./PilotPanel.module.css";

type Props = {
  ventureId: string;
  inline?: boolean;
  conversationId?: string | null;
  draft?: unknown;
  apps?: AppChoice[];
  onRevision?: (id: string) => void;
  onChange?: () => void;
};

type Operation = "start" | "open" | "check" | "trial" | "stop";
const pending = {start:"Starting…", open:"Opening…", check:"Checking…", trial:"Checking results…", stop:"Stopping…"};
const date = (value: string) => new Date(value).toLocaleString(undefined, {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"});
const amount = (value: number) => value > 0 && value < .01 ? "under $0.01" : "$" + value.toFixed(2);

export function PilotPanel({ ventureId, inline, conversationId, draft, apps, onRevision, onChange }: Props) {
  const base = "/api/ventures/" + encodeURIComponent(ventureId);
  const [data, setData] = useState<Pilot>();
  const [choices, setChoices] = useState<AppChoice[]>([]);
  const [open, setOpen] = useState(!!inline);
  const [entry, setEntry] = useState<TrialEntry>();
  const [error, setError] = useState("");
  const [readError, setReadError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<Operation>();
  const generation = useRef(0), working = useRef(false), latest = useRef("");
  const previous = useRef<Pilot | undefined>(undefined);
  const active = data?.state === "watching" || data?.state === "paused";
  const rehearsal = data && data.state !== "inactive" && data.rehearsal;
  const trial = data?.history[0];
  const running = trial?.revision_status === "running" || trial?.revision_status === "pending";
  const entryKey = useCallback((watch?: Pilot) => {
    if (!isLocalConsole() || (watch?.state !== "watching" && watch?.state !== "paused") || watch.sample_size > 25
        || (conversationId && watch.conversation_id && conversationId !== watch.conversation_id)) return null;
    return trialKey(verifiedSessionSubject(), ventureId, watch.watch_id);
  }, [ventureId, conversationId]);
  const key = entryKey(data);
  const input = key && entry?.key === key ? entry : undefined;

  const refresh = useCallback(async (restore = false) => {
    if (working.current) return;
    const version = ++generation.current;
    const session = await ensureSession();
    if (version !== generation.current) return;
    if (!session.ok || !verifiedSessionSubject()) return setReadError("Reopen this venture to see its pilot.");
    const epoch = verifiedSessionEpoch();
    const result = await api(base + "/pilot", {cache:"no-store", signal:AbortSignal.timeout(15_000)});
    if (version !== generation.current || epoch !== verifiedSessionEpoch()) return;
    if (!result.ok) return setReadError("Couldn’t load the pilot. Check that your own local venture is open.");
    const next = result.data as Pilot;
    const nextKey = entryKey(next);
    const saved = next.state === "watching" ? loadTrialEntry(draftStorage(), nextKey, next) : undefined;
    setEntry(current => current?.key === nextKey ? current : saved);
    if (restore && saved) setOpen(true);
    setData(next);
    setReadError("");
  }, [base, entryKey]);

  useEffect(() => {
    const reset = () => {
      generation.current++; working.current = false;
      previous.current = undefined; latest.current = ""; setReadError("");
      setData(undefined); setEntry(undefined); setChoices([]); setBusy(undefined); setNote(""); setError("");
      void refresh(true);
    };
    window.addEventListener("supymem-session-changed", reset);
    const changed = (event: Event) => {
      if ((event as CustomEvent).detail?.ventureId === ventureId) void refresh();
    };
    if (!inline) window.addEventListener("supymem:builds-changed", changed);
    if (!inline && window.location.hash === "#pilot") {
      setOpen(true);
      document.getElementById("pilot")?.scrollIntoView({block:"start"});
    }
    reset();
    return () => {
      generation.current++;
      window.removeEventListener("supymem-session-changed", reset);
      window.removeEventListener("supymem:builds-changed", changed);
    };
  }, [inline, ventureId, refresh]);
  useEffect(() => {
    if (!open || apps || active || !data?.state) return;
    let cancelled = false;
    const epoch = verifiedSessionEpoch();
    void api(base + "/model-apps").then(result => {
      if (!cancelled && verifiedSessionEpoch() === epoch && result.ok && Array.isArray(result.data)) setChoices(result.data);
    });
    return () => { cancelled = true; };
  }, [base, open, apps, active, data?.state]);
  useEffect(() => {
    // A watched pilot may finish while collapsed. An idle setup form has nothing to poll.
    if (active) return watchActivity(null, refresh, false, {reconcile:true});
  }, [active, refresh]);
  useEffect(() => {
    if (busy || !running || data?.state !== "watching") return;
    const timer = window.setTimeout(() => { if (!document.hidden) void refresh(); }, 5000);
    return () => window.clearTimeout(timer);
  }, [busy, running, data, refresh]);
  useEffect(() => {
    if (!data || previous.current === data) return;
    const prior = previous.current;
    previous.current = data;
    if (prior && data.state !== "inactive" && (!conversationId || data.conversation_id === conversationId)) {
      const seen = new Map(prior.history.map(row => [row.id, row] as const));
      if (data.history.some(row => {
        const old = seen.get(row.id);
        return !old || old.revision_status !== row.revision_status || old.revision?.id !== row.revision?.id;
      })) {
        setNote("");
        onChange?.();
      }
    }
    const id = data.history.find(row => row.revision)?.revision?.id;
    if (id && latest.current !== id) { latest.current = id; onRevision?.(id); }
  }, [data, conversationId, onChange, onRevision]);

  async function act(action: Operation, form?: FormData) {
    if (!data || working.current || !verifiedSessionSubject()) return;
    if (action === "trial" && (data.state !== "watching" || !input || !form || input.key !== entryKey(data))) return;
    working.current = true;
    const version = ++generation.current, epoch = verifiedSessionEpoch();
    const current = () => version === generation.current && epoch === verifiedSessionEpoch();
    setBusy(action); setError(""); setNote("");
    try {
      const body = action === "start" && form ? readCriteria(form, conversationId)
        : action === "open" ? {} : {watch_id: data.watch_id,
          ...(action === "trial" && form && data.state === "watching" && {rows: readTrial(form, data)})};
      // Persist before sending. A service restart must never silently retry a trial.
      const sent = action === "trial" && input && form && data.state === "watching"
        ? saveTrialEntry(draftStorage(), input.key, data, form, true) : undefined;
      if (sent) setEntry(sent);
      const result = await api(base + "/pilot/" + action, {method:"POST", body: JSON.stringify(body)});
      if (!current()) return;
      if (!result.ok) {
        if (sent && form && data.state === "watching") {
          if (result.status === 422) {
            setEntry(saveTrialEntry(draftStorage(), sent.key, data, form));
            setError("Check for missing or reused observations. Leave credentials out of the results.");
          }
          return;
        }
        const detail = (result.data as {detail?: unknown} | null)?.detail;
        setError(typeof detail === "string" ? detail : "Couldn’t confirm this change. Refresh the pilot before trying again.");
        return;
      }
      const next = result.data as Pilot;
      if (sent && (next?.watch_id !== data.watch_id || !next.history?.length || next.state !== "watching")) return;
      if (sent || action === "stop" && input) {
        clearTrialEntry(draftStorage(), sent ?? input!);
        setEntry(undefined);
      }
      setReadError("");
      setData(next);
      if (action === "trial" && next.history[0]?.id === trial?.id) setNote("These observations were already counted.");
      if (action === "check" && next.history[0]?.id === trial?.id) setNote("Checked the folder. No new trial.");
    } catch (reason) {
      if (current()) setError(reason instanceof Error ? reason.message : "Check your entries and try again.");
    } finally {
      if (current()) { working.current = false; setBusy(undefined); }
    }
  }
  function submit(action: "start" | "trial") {
    return (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault(); event.stopPropagation();
      void act(action, new FormData(event.currentTarget));
    };
  }
  const control = (action: Operation, label: string) => <button type="button" disabled={!!busy}
    onClick={() => void act(action)}>{busy === action ? pending[action] : label}</button>;
  const revisionLink = (revision?: AppChoice | null) => inline && revision &&
    <ChatAnchor href={"/v/" + encodeURIComponent(ventureId) + "/builds"}>View {revision.title} in Builds</ChatAnchor>;
  return <div className={styles.panel} id={inline ? undefined : "pilot"}>
    <button type="button" className={styles.heading} aria-expanded={open}
      onClick={() => { if (!open) void refresh(); setOpen(!open); }}>
      <strong>{rehearsal ? "Pilot rehearsal" : "Customer pilot"}</strong>
      <span>{active ? verdict(trial) : data?.state === "stopped" ? "Stopped" : data?.state === "expired" ? "Ended" : "Set targets"}</span>
      <span aria-hidden>{open ? "−" : "+"}</span>
    </button>
    {open && <div className={styles.content}>
      {!data && !error && !readError && <p role="status">Checking the current pilot…</p>}
      {data && data.state !== "inactive" && <>
        <strong>{data.goal}</strong>
        {rehearsal && <p>These are simulated results. Start a separate pilot with real participants to assess adoption.</p>}
        <p>{data.state === "watching" ? (data.next_check_at ? "Next check " + date(data.next_check_at) : "Watching for results") +
          " · Ends " + date(data.expires_at) : data.state === "paused" ? "Paused. Check Background work and your venture status." :
          data.state === "expired" ? "The watch ended." : "The watch stopped."}
          {active && data.revise_id ? " · " + amount(data.remaining_usd) + " left today" : ""}</p>
        {data.rules.map(rule => {
          const count = trial?.counts[rule.field];
          const met = count === undefined ? undefined : rule.op === ">=" ? count >= rule.value : count <= rule.value;
          return <div className={styles.rule} key={rule.field}>
            <span>{readable(rule.field)}</span><span>{rule.op === ">=" ? "At least " : "At most "}{rule.value}</span>
            <b data-met={met}>{count === undefined ? "Pending" : count + "/" + data.sample_size}</b>
          </div>;
        })}
        {trial?.regression && <strong className={styles.warning}>
          {rehearsal ? "The previous rehearsal passed. This one missed a target." : "A previous pass has slipped. Hold release."}
        </strong>}
        {trial?.decision === "incomplete" && <p>{trial.summary}</p>}
        {trial?.revision_note && <p>{trial.revision_note}</p>}
        {running && <p role="status">Preparing a private revision. The original stays intact.</p>}
        {revisionLink(trial?.revision)}
        {data.history.length > 0 && <details><summary>Trial history ({data.history.length})</summary>
          {data.history.map(item => <div className={styles.result} key={item.id}>
            <b>{verdict(item)}</b> · {date(item.checked_at)}{item.cost_usd > 0 && " · " + amount(item.cost_usd)}
            <p>{item.summary}</p>
            {item !== trial && item.revision_note && <p>{item.revision_note}</p>}
            {item !== trial && revisionLink(item.revision)}
            <small>{item.file}</small>
          </div>)}
        </details>}
        {active && <div className={styles.actions}>
          {data.state === "watching" && <>
            {key && <button type="button" disabled={!!busy} onClick={() => {
              if (input) { clearTrialEntry(draftStorage(), input); setEntry(undefined); }
              else setEntry(loadTrialEntry(draftStorage(), key, data) ?? {key, values:{}, pending:false, stored:!!draftStorage()});
              setError(""); setNote("");
            }}>
              {input ? "Discard entry" : "Enter results"}
            </button>}
            {control("check","Check now")}
          </>}
          {control("open","Open folder")}{control("stop","Stop watching")}
        </div>}
        {input && data.state === "watching" && <TrialForm key={input.key} entry={input} criteria={data} busy={busy}
          submit={submit("trial")} change={form => {
            if (!working.current && input.key === entryKey(data)) setEntry(saveTrialEntry(draftStorage(), input.key, data, form));
          }} />}
        {active && <details><summary>Use files instead</summary>
          <p>Add one CSV or JSON array per trial, with exactly {data.sample_size} rows. Give each row an anonymous ID and a distinct source or observation. Use true or false for each check.</p>
          <code>{["id","evidence",...data.rules.map(rule => rule.field)].join(",")}</code>
          <p>{data.folder}</p>
        </details>}
      </>}
      {data && !active && <SetupForm key={data.watch_id ?? "new"} draft={proposal(draft)}
        apps={apps ?? choices} busy={busy} submit={submit("start")} />}
      {(error || readError) && <div><ErrorNotice error={error || readError} source="builds.pilot" className={styles.warning} />
        <button type="button" onClick={() => { setError(""); void refresh(); }}>Refresh pilot</button></div>}
      {note && <p role="status">{note}</p>}
    </div>}
  </div>;
}

type FormProps = { busy?: Operation; submit: (event: FormEvent<HTMLFormElement>) => void };

function SetupForm({ draft, apps, busy, submit }: FormProps & {draft?: Criteria; apps: AppChoice[]}) {
  const [rules, setRules] = useState(() => (draft?.rules ?? [
    {field:"finished_alone", op:">=", value:4}, {field:"blocked", op:"<=", value:0},
  ]).map((rule, key) => ({...rule, key})));
  const next = useRef(rules.length);
  const [selected, setRevise] = useState("");
  const options = apps.flatMap((app, i) => app.archived_idea || app.script ? [] : [
    <option key={app.id} value={app.id}>Revise a private copy of {app.title} #{app.version ?? apps.length-i}</option>,
  ]);
  const revise = apps.some(app => app.id === selected && !app.archived_idea && !app.script) ? selected : "";
  return <form onSubmit={submit}>
    <fieldset disabled={!!busy}>
      <label>What should this pilot check?
        <input name="goal" required maxLength={800} defaultValue={draft?.goal} placeholder="Complete setup without help" />
        <small>For a rehearsal, start the goal with “Simulate”.</small>
      </label>
      <div className={styles.pair}>
        <label>People per trial<input name="sample_size" type="number" required min={1} max={1000} defaultValue={draft?.sample_size ?? 5} /></label>
        <label>Watch for (days)<input name="days" type="number" required min={1} max={365} defaultValue={draft?.days ?? 7} /></label>
      </div>
      <b>Each trial must meet every target</b>
      {rules.map((rule, index) => <div className={styles.criteria} key={rule.key}>
        <input name="field" aria-label={"Check " + (index+1)} defaultValue={readable(rule.field)} maxLength={48} required />
        <select name="direction" aria-label={"Target " + (index+1)} defaultValue={rule.op}>
          <option value=">=">At least</option><option value="<=">At most</option>
        </select>
        <input aria-label={"Count " + (index+1)} name="limit" type="number" min={0} required max={1000} defaultValue={rule.value} />
        {rules.length > 1 && <button type="button" aria-label={"Remove check " + (index+1)}
          onClick={() => setRules(rules.filter(row => row.key !== rule.key))}>×</button>}
      </div>)}
      {rules.length < 8 && <button type="button" onClick={() => setRules([...rules, {key:next.current++,field:"",value:1,op:">="}])}>Add a check</button>}
      {options.length > 0 && <label>If a trial misses a target
        <select name="revise_id" value={revise} onChange={e => setRevise(e.target.value)}>
          <option value="">Report what failed</option>
          {options}
        </select>
      </label>}
      {revise && <label>Daily model limit (USD)<input name="daily_budget_usd" type="number" min={.01} max={50} step={.01} required />
        <span>Your model receives the goal, trial counts and selected app code. A new version still needs a fresh pilot.</span></label>}
      <small>Checks run on this computer while Supymem is open and awake. No messages or releases.</small>
      <button type="submit" className={styles.primary}>{busy === "start" ? pending.start : "Start watching"}</button>
    </fieldset>
  </form>;
}

function TrialForm({ criteria, entry, busy, submit, change }: FormProps & {
  criteria: Criteria & {rehearsal?: boolean}; entry: TrialEntry; change: (form: FormData) => void;
}) {
  const participant = criteria.rehearsal ? "Simulated case" : "Person";
  return <form onSubmit={submit} onChange={event => change(new FormData(event.currentTarget))} autoComplete="off">
    <fieldset disabled={!!busy}>
      <b>One observation per {participant.toLowerCase()}</b>
      {!entry.stored && <small role="status">Local draft storage is unavailable. Keep this screen open.</small>}
      {entry.pending && !busy && <p role="status">Submission unconfirmed. Check trial history or retry unchanged answers. They only count once.</p>}
      {Array.from({length:criteria.sample_size}, (_, i) => <div className={styles.record} key={i}>
        <label>{participant} {i+1}<input name={"evidence-" + i} defaultValue={entry.values["evidence-" + i]}
          maxLength={800} required placeholder="Observation or source" /></label>
        <div className={styles.pair}>
          {criteria.rules.map(({field}) => {
            const name = i + "-" + field;
            return <fieldset key={field} className={styles.choice} aria-label={readable(field) + " for " + participant.toLowerCase() + " " + (i+1)}>
              <legend>{readable(field)}</legend>
              {["yes","no"].map(value => <label key={value}>
                <input type="radio" name={name} value={value} required defaultChecked={entry.values[name] === value} />
                {value === "yes" ? "Yes" : "No"}
              </label>)}
            </fieldset>;
          })}
        </div>
      </div>)}
      <button type="submit" className={styles.primary}>
        {busy === "trial" ? pending.trial : entry.pending ? "Retry this trial" : "Check this trial"}
      </button>
    </fieldset>
  </form>;
}
