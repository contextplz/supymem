"use client";

import { useEffect, useRef, useState } from "react";
import { api, verifiedSessionEpoch, verifiedSessionSubject } from "@/lib/client";
import { useActivityRefresh, watchActivity } from "@/lib/activityRefresh";
import { useLocalMode } from "@/components/layout/LocalModeBoundary";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";

type Routine = {
  id: string; title: string; state: string; timezone: string; conversation_id?: string | null;
  quiet_hours: { start: string; end: string }; next_fire_at: string | null;
};

const reviewTitle = "Private founder review";
const prerequisites = { routines: "Routines", background_work: "Background work", content: "Draft content" };
type Feature = keyof typeof prerequisites;
type Change = "create" | "pause" | "resume" | "delete" | "edit";
const field = { maxWidth: "100%", boxSizing: "border-box" } as const;

async function readRoutines(path: string): Promise<Routine[]> {
  const result = await api(path);
  const items = (result.data as { items?: Routine[] })?.items;
  if (!result.ok || !Array.isArray(items)) throw new Error();
  return items;
}

function nextCheck(item: Routine) {
  if (!item.next_fire_at) return "Not scheduled";
  const date = new Date(item.next_fire_at);
  try {
    return `Next check ${date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: item.timezone })} (${item.timezone})`;
  } catch { return `Next check ${date.toUTCString()}`; }
}

export function RoutinesSettings({ ventureId, workspaceId }: { ventureId: string; workspaceId: string }) {
  const local = useLocalMode();
  const activity = useActivityRefresh(ventureId);
  const [items, setItems] = useState<Routine[]>([]);
  const [loaded, setLoaded] = useState<{ owner: string; ok: boolean } | null>(null);
  const [missing, setMissing] = useState<Feature[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const generation = useRef(0), flight = useRef<{reload: boolean} | null>(null);
  const owner = `${verifiedSessionSubject()}:${verifiedSessionEpoch()}:${workspaceId}:${ventureId}`;
  const active = useRef(owner); active.current = owner;
  const [refresh, setRefresh] = useState(0);
  const path = `/api/ventures/${encodeURIComponent(ventureId)}/routines`;
  const sameOwner = () => !!verifiedSessionSubject() && !!workspaceId && active.current === owner
    && owner === `${verifiedSessionSubject()}:${verifiedSessionEpoch()}:${workspaceId}:${ventureId}`;

  useEffect(() => {
    async function load() {
      const ticket = ++generation.current;
      flight.current = null; setLoaded(null); setItems([]); setBusy(""); setError(""); setMissing([]);
      if (!sameOwner()) return;
      const current = () => ticket === generation.current && sameOwner();
      try {
        const config = await api(local ? "/api/local/capabilities" : "/api/ui-config");
        if (!current()) return;
        if (!config.ok) throw new Error();
        if (local) {
          const features = (config.data as { capabilities?: {name: string; state: string}[] })?.capabilities;
          if (!Array.isArray(features)) throw new Error();
          setMissing((Object.keys(prerequisites) as Feature[]).filter(key =>
            !features.some(feature => feature.name === key && feature.state === "ready")));
        } else if ((config.data as { routines_v1?: boolean })?.routines_v1 !== true) return;
        const routines = await readRoutines(path);
        if (!current()) return;
        setItems(routines);
        setLoaded({owner, ok: true});
      } catch { if (current()) { setError("Your routines could not be loaded."); setLoaded({owner, ok: false}); } }
    }
    const changed = (event: Event) => {
      const detail = (event as CustomEvent<{ventureId: string; source?: string}>).detail;
      if (detail?.ventureId !== ventureId || detail.source === "settings" || !sameOwner()) return;
      if (flight.current) flight.current.reload = true;
      else void load();
    };
    void load(); window.addEventListener("supymem-session-changed", load);
    if (local) window.addEventListener("supymem:routines-changed", changed);
    return () => {
      ++generation.current; flight.current = null;
      window.removeEventListener("supymem-session-changed", load);
      window.removeEventListener("supymem:routines-changed", changed);
    };
  }, [owner, local, path, refresh, ventureId]);

  useEffect(() => {
    if (!local || !loaded?.ok || loaded.owner !== owner) return;
    const scheduled = items.filter(item => item.state === "submitted" && item.next_fire_at);
    if (!scheduled.length) return;
    let live = true;
    const stop = watchActivity(activity, async () => {
      const ticket = generation.current;
      const current = () => live && !flight.current && generation.current === ticket && sameOwner();
      const due = scheduled.filter(item => Date.parse(item.next_fire_at ?? "") <= Date.now());
      if (!due.length || !current()) return;
      const latest = await readRoutines(path).catch(() => null);
      if (!latest || !current()) return;
      if (due.some(item => latest.find(saved => saved.id === item.id)?.next_fire_at !== item.next_fire_at)) {
        live = false;
        setItems(latest);
        activity?.changed();
      }
    }, false, { reconcile: true });
    return () => { live = false; stop(); };
  }, [activity, items, loaded, local, owner, path]);

  async function change(operation: Change, item?: Routine, settings?: object) {
    if (!sameOwner() || flight.current || loaded?.owner !== owner || !loaded.ok) return;
    const ticket = ++generation.current, request = {reload: false};
    flight.current = request; setBusy(item?.id || "create"); setError("");
    const current = () => ticket === generation.current && flight.current === request && sameOwner();
    const url = item ? `${path}/${encodeURIComponent(item.id)}` : path;
    const suffix = operation === "pause" || operation === "resume" ? "/" + operation : "";
    try {
      const result = await api(url + suffix, {
        method: operation === "edit" ? "PATCH" : operation === "delete" ? "DELETE" : "POST",
        ...(settings ? {body: JSON.stringify(settings)} : {}),
      });
      if (!current()) return;
      const detail = (result.data as {detail?: unknown})?.detail;
      if (!result.ok && [403, 422].includes(result.status) && typeof detail === "string") {
        setError(detail); return;
      }
      const updated = result.data as Routine;
      if (!result.ok) throw new Error();
      if (operation === "delete") {
        setItems(previous => previous.filter(saved => saved.id !== item?.id));
      } else {
        if (!updated?.id || (item && updated.id !== item.id)) throw new Error();
        setItems(previous => previous.some(saved => saved.id === updated.id)
          ? previous.map(saved => saved.id === updated.id ? updated : saved) : [...previous, updated]);
      }
      if (local) {
        window.dispatchEvent(new CustomEvent("supymem:routines-changed", {detail: {ventureId, source: "settings"}}));
        activity?.changed();
      }
    } catch { if (current()) setError("Your routine change could not be confirmed. Refresh before trying again."); }
    finally {
      if (current()) {
        flight.current = null; setBusy("");
        if (request.reload) setRefresh(value => value + 1);
      }
    }
  }

  if (!sameOwner()) return null;
  if (loaded?.owner !== owner) return local ? <p role="status">Checking schedules…</p> : null;
  const disabled = !!busy;
  const off = missing.includes("routines");
  const hasReview = items.some(item => item.title === reviewTitle);
  return <section className="panel-card" aria-label="Your routines" style={{overflowWrap: "anywhere"}}>
    <h3>Your routines</h3>
    {local && loaded.ok && <>
      {missing.length > 0 && <p>To schedule private reviews, check {missing.map(key => prerequisites[key]).join(", ")}.
        {" "}<a href={`/settings/local/capabilities#${missing[0]}-title`}>Open Capabilities</a></p>}
      {!hasReview && !missing.length && <form aria-label="Schedule daily founder review" onSubmit={event => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        void change("create", undefined, { goal: `Every day at ${values.get("time")} run a founder review`, timezone: String(values.get("timezone")).trim() });
      }}>
        <p>Charlie checks for new evidence and drafts your next step in a private chat. Reviews use your model budget.</p>
        <label>Daily at <input name="time" type="time" required defaultValue="09:00" disabled={disabled} /></label>{" "}
        <label>Timezone <input style={field} name="timezone" required maxLength={80} defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"} disabled={disabled} /></label>
        <p>Quiet hours from 22:00 to 08:00 move checks to 08:00.</p>
        <button type="submit" className="secondary sm" disabled={disabled}>{busy === "create" ? "Scheduling…" : "Schedule daily review"}</button>
      </form>}
      {(hasReview || !missing.length) && <p>Keep Supymem open and the computer awake. Charlie checks for changes since the last review in this routine’s private chat.</p>}
      {hasReview && <p>Choose “Add pilot result” below a review and send what happened. Charlie runs a new private review.</p>}
    </>}
    {!local && !items.length && !error && <p>You have no saved routines.</p>}
    <ul>{items.map(item => {
      const paused = item.state === "paused";
      const archived = local && item.conversation_id === null;
      const blocked = off || (item.title === reviewTitle && missing.length > 0) || archived;
      const resume = local && paused;
      return <li key={item.id}>
        <strong>{item.title}</strong>
        <p>{paused ? "Paused" : blocked ? "Waiting for setup" : nextCheck(item)}</p>
        {archived && <p>Restore the original private chat from Archived.</p>}
        {local && item.conversation_id && <button type="button" className="secondary sm" disabled={disabled}
          onClick={() => { if (sameOwner()) window.dispatchEvent(new CustomEvent("supymem:chat-jump", {detail: {id: item.conversation_id, ventureId}})); }}>Open private chat</button>}
        <button type="button" className="secondary sm" aria-label={`${resume ? "Resume" : "Pause"} ${item.title}`}
          disabled={disabled || (paused && (!resume || blocked))}
          onClick={() => void change(resume ? "resume" : "pause", item)}>{resume ? "Resume" : "Pause"}</button>
        {resume && !blocked && <p>Resuming starts at the next scheduled time. Reviews use your model budget.</p>}
        <details><summary>Schedule settings</summary>
          <form style={{display: "grid", gap: 8, gridTemplateColumns: "minmax(0, 1fr)"}} key={`${owner}:${item.id}:${item.timezone}:${item.quiet_hours.start}:${item.quiet_hours.end}`} onSubmit={event => {
            event.preventDefault(); const values = new FormData(event.currentTarget);
            void change("edit", item, { timezone: String(values.get("timezone")).trim(), quiet_hours: { start: String(values.get("start")), end: String(values.get("end")) } });
          }}>
            <label>Timezone <input style={field} name="timezone" required maxLength={80} defaultValue={item.timezone} disabled={disabled || off} /></label>
            <label>Quiet hours start <input style={field} name="start" type="time" required defaultValue={item.quiet_hours.start} disabled={disabled || off} /></label>
            <label>Quiet hours end <input style={field} name="end" type="time" required defaultValue={item.quiet_hours.end} disabled={disabled || off} /></label>
            <button type="submit" className="secondary sm" disabled={disabled || off}>Save schedule settings</button>
          </form>
          <button type="button" className="secondary sm" aria-label={`Delete ${item.title}`} disabled={disabled} onClick={() => void change("delete", item)}>Delete</button>
        </details>
      </li>;
    })}</ul>
    <ErrorNotice error={error} source="settings.routines" />
    {error && <button type="button" disabled={disabled} onClick={() => setRefresh(value => value + 1)}>Refresh saved status</button>}
  </section>;
}
