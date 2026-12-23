"use client";

import "./builds.css";
import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { redirect, useParams, useSearchParams } from "next/navigation";
import { AppShell } from "@/components/layout/AppShell";
import { api, downloadFile, ensureSession, verifiedSessionEpoch, verifiedSessionSubject } from "@/lib/client";
import { isLocalConsole } from "@/lib/localMode";
import { codingToolLabel, safeLoopText } from "@/lib/loopProgress";
import { apiErrorCode, apiFailure } from "@/lib/apiFailure";
import { routeInChat, savedBuildActivity } from "@/lib/chatRouteAction";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";
import { BuildWithTool } from "@/components/builds/BuildWithTool";
import { PilotPanel } from "@/components/builds/PilotPanel";

export default function BuildsPage() {
  return <Suspense fallback={<p>Loading build selection…</p>}><BuildRoute /></Suspense>;
}

function BuildRoute() {
  const ventureId = String(useParams().ventureId || "");
  const search = useSearchParams();
  if (!isLocalConsole()) return <p>Open the Supymem desktop app to view your builds.</p>;
  const activity = savedBuildActivity(ventureId, search.get("run"));
  if (activity) redirect(activity);
  return <LocalBuildWorkspace key={ventureId} ventureId={ventureId} />;
}

function buildReceiptMatches(data: unknown, id: string, ventureId: string): boolean {
  const order = data as { id?: unknown; venture_id?: unknown } | null;
  return order?.id === id && order.venture_id === ventureId;
}

type Revision = {id: string; title: string; version: number};
// Unsent text stays in this window across chat navigation. Never restore a dispatched request or cross sessions.
const briefs = new Map<string, {epoch: number; subject: string; instruction: string; revision: Revision | null}>();

function LocalBuildWorkspace({ ventureId }: { ventureId: string }) {
  const owner = useRef(ventureId), dispatch = useRef(false);
  const attempt = useRef<{ id: string; epoch: number; subject: string; provider: string } | null>(null);
  const modelPath = `/api/ventures/${encodeURIComponent(ventureId)}/model-apps`;
  const [apps, setApps] = useState<{id: string; title: string; previous?: string; version: number; archived_idea?: boolean; script?: boolean;
    founder_check?: {verified: boolean; message: string}; check?: {
    verified: boolean; expected: string; steps: string[]; message: string;
  }}[]>([]);
  const saved = briefs.get(ventureId);
  const brief = saved && saved.epoch === verifiedSessionEpoch() && saved.subject === verifiedSessionSubject() ? saved : null;
  const [revision, setRevision] = useState<Revision | null>(brief?.revision ?? null);
  const canRevise = !revision || apps.some(app => app.id === revision.id && !app.archived_idea);
  const [opening, setOpening] = useState("");
  const [checking, setChecking] = useState("");
  const [modelBusy, setModelBusy] = useState(false);
  const [instruction, setInstruction] = useState(brief?.instruction ?? "");
  const [busy, setBusy] = useState(false), [held, setHeld] = useState(false);
  const [orders, setOrders] = useState<Array<{id: string; state: string; title?: string; manifest?: {
    title: string; coding_loop_verification?: {provider: string; phase?: string};
    coding_verification?: {provider: string} } }> | null>(null);
  const [error, setError] = useState("");
  const [appError, setAppError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [retryReady, setRetryReady] = useState(false);
  const [recovered, setRecovered] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [updates, setUpdates] = useState(0);
  useEffect(() => {
    const subject = verifiedSessionSubject();
    if (!subject || held || modelBusy || !instruction) briefs.delete(ventureId);
    else briefs.set(ventureId, {epoch: verifiedSessionEpoch(), subject, instruction, revision});
  }, [ventureId, instruction, revision, modelBusy, held]);
  useEffect(() => {
    owner.current = ventureId;
    return () => { owner.current = ""; };
  }, [ventureId]);
  function currentOwner(scope: { epoch: number; subject: string | null }) {
    return !!scope.subject && owner.current === ventureId && scope.subject === verifiedSessionSubject() && scope.epoch === verifiedSessionEpoch();
  }
  const saving = useRef(false);
  const [savingId, setSavingId] = useState("");
  const [saveNote, setSaveNote] = useState("");
  async function replayExample(id: string) {
    const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
    if (dispatch.current || !currentOwner(scope)) return;
    dispatch.current = true;
    setBusy(true); setChecking(id); setError(""); setSaveNote("");
    const failed = "Couldn’t repeat this check. Refresh builds to see the last result.";
    try {
      const result = await api(modelPath + "/" + encodeURIComponent(id) + "/check", { method: "POST" });
      if (!currentOwner(scope)) return;
      const receipt = result.data as { id?: string; detail?: unknown } | null;
      if (result.ok && receipt?.id === id) setRefresh(value => value + 1);
      else setError(typeof receipt?.detail === "string" ? receipt.detail : failed);
    } catch {
      if (currentOwner(scope)) setError(failed);
    } finally {
      dispatch.current = false;
      if (currentOwner(scope)) { setChecking(""); setBusy(false); }
    }
  }
  async function openApp(app: {id: string; title: string}) {
    const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
    if (saving.current || !currentOwner(scope)) return;
    saving.current = true;
    setOpening(app.id); setError(""); setSaveNote("");
    const failed = "Couldn’t open the preview. Check your browser or download the app.";
    try {
      const result = await api(modelPath + "/" + encodeURIComponent(app.id) + "/open", { method: "POST" });
      if (!currentOwner(scope)) return;
      const receipt = result.data as { id?: string; requested?: boolean } | null;
      if (result.ok && receipt?.id === app.id && receipt.requested) setSaveNote("Check your browser for " + app.title + ".");
      else setError(failed);
    } catch {
      if (currentOwner(scope)) setError(failed);
    } finally {
      saving.current = false;
      if (currentOwner(scope)) setOpening("");
    }
  }
  async function saveApp(app: {id: string; title: string}) {
    const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
    if (saving.current || !currentOwner(scope)) return;
    saving.current = true;
    setSavingId(app.id); setSaveNote(""); setError("");
    const name = app.title.replace(/[^a-zA-Z0-9]+/g, "-").slice(0, 72).replace(/^-|-$/g, "") || "app";
    try {
      const ok = await downloadFile(`${modelPath}/${encodeURIComponent(app.id)}.zip`, `Supymem-${name}.zip`);
      if (!currentOwner(scope)) return;
      if (ok) setSaveNote("Exported " + app.title + ". On desktop, look in Supymem Exports in your home folder.");
      else setError("Couldn’t save the ZIP. Check your available disk space and try again.");
    } finally {
      saving.current = false;
      if (currentOwner(scope)) setSavingId("");
    }
  }
  async function reconcileBuild(current: () => boolean) {
    const saved = attempt.current;
    if (!saved || dispatch.current || !currentOwner(saved)) return;
    const result = await api(`/api/ventures/${encodeURIComponent(ventureId)}/device-work-orders/${saved.id}`);
    if (!current() || !currentOwner(saved) || attempt.current !== saved || dispatch.current) return;
    if (result.ok && buildReceiptMatches(result.data, saved.id, ventureId)) {
      attempt.current = null; setRecovered(saved.id); setHeld(false); setRetryReady(false); setInstruction(""); setError("");
    } else if (result.status === 404) {
      setRetryReady(true); setError("");
    }
  }
  async function buildWithModel() {
    if (!instruction.trim() || dispatch.current || held || !canRevise) return;
    const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
    if (!scope.subject || !currentOwner(scope)) return;
    dispatch.current = true;
    setBusy(true); setModelBusy(true); setError("");
    try {
      const result = await api(modelPath, { method: "POST", body: JSON.stringify({
        prompt: instruction.trim(), ...(revision && { revise_id: revision.id }),
      }) });
      if (!currentOwner(scope)) return;
      if (!result.ok) {
        const detail = (result.data as {detail?: unknown} | null)?.detail;
        setError(typeof detail === "string" ? detail : "Check your model and spending limit in Settings. Refresh builds before retrying.");
        return;
      }
      setInstruction(""); setRevision(null); setSaveNote("");
      setRefresh(value => value + 1);
    } catch {
      if (currentOwner(scope)) setError("Refresh builds to check whether your app was saved before retrying.");
    } finally {
      if (currentOwner(scope)) { dispatch.current = false; setBusy(false); setModelBusy(false); }
    }
  }
  // A background receipt or a return to this window can change the list without changing the brief or tool.
  useEffect(() => {
    let cancelled = false, queued = false;
    function wake(event: Event) {
      if (event.type === "supymem:builds-changed" && (event as CustomEvent).detail?.ventureId !== ventureId) return;
      if (document.hidden || queued) return;
      queued = true;
      queueMicrotask(() => {
        queued = false;
        if (!cancelled && !document.hidden) setUpdates(n => n + 1);
      });
    }
    window.addEventListener("focus", wake);
    window.addEventListener("online", wake);
    window.addEventListener("supymem:builds-changed", wake);
    document.addEventListener("visibilitychange", wake);
    return () => {
      cancelled = true;
      window.removeEventListener("focus", wake);
      window.removeEventListener("online", wake);
      window.removeEventListener("supymem:builds-changed", wake);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [ventureId]);
  useEffect(() => {
    let active = true;
    const failed = "Couldn’t load your browser apps. Choose Refresh builds.";
    void ensureSession().then(async () => {
      if (!active) return;
      const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
      const result = await api(modelPath, {cache:"no-store", signal:AbortSignal.timeout(15_000)});
      if (!active || !currentOwner(scope)) return;
      if (!result.ok || !Array.isArray(result.data)) return setAppError(failed);
      setApps(result.data.map((app, i, rows) => ({...app, version: rows.length - i})));
      setAppError("");
    }).catch(() => { if (active) setAppError(failed); });
    return () => { active = false; };
  }, [modelPath, refresh, updates]);
  async function requestBuild(provider: string) {
    if (dispatch.current || owner.current !== ventureId || !instruction.trim() || (attempt.current && !retryReady)) return;
    const epoch = verifiedSessionEpoch(), subject = verifiedSessionSubject();
    if (!subject) {setError("Restart your local app, then open your venture and retry your build."); return;}
    dispatch.current = true; setBusy(true); setError(""); setRecovered("");
    const retry = attempt.current;
    const current = () => currentOwner({ epoch, subject });
    const uncertain = "Your build request could not be confirmed. Choose Refresh builds to check it before retrying.";
    try {
      await ensureSession();
      if (!current() || (retry && !currentOwner(retry))) return;
      const id = retry?.id || `dwo_${crypto.randomUUID().replaceAll("-", "")}`;
      const selected = retry?.provider ?? provider;
      attempt.current = { id, epoch, subject, provider: selected }; setHeld(true); setRetryReady(false);
      const result = await api("/api/coding/dispatch", {method: "POST", body: JSON.stringify({venture_id: ventureId, prompt: instruction.trim(), kind: "product", order_id: id, prefs: [selected]})});
      if (!current()) return;
      if (!result.ok) {
        const refused = [400, 401, 402, 403, 409, 422, 423, 429].includes(result.status);
        if (!retry && refused) { attempt.current = null; setHeld(false); }
        const setup = (result.data as {detail?: {message?: unknown}} | null)?.detail?.message;
        const code = apiErrorCode(result);
        setError(!refused ? uncertain
          : code === "build_tool_mismatch" ? "Choose the same coding tool you named in the request, or remove tool names from the request."
          : code === "build_request_contains_secret" ? "Remove credentials from your request. Save keys in Settings > Keys and connections."
          : code === "build_tool_needs_setup" || code === "device_project_source_required"
          ? (typeof setup === "string" && setup) || "Connect your coding tool in Settings > Keys and connections > Coding tools, then retry your build."
          : apiFailure(result, "starting your coding tool"));
        return;
      }
      if (!buildReceiptMatches(result.data, id, ventureId)) {
        setError(uncertain); return;
      }
      attempt.current = null; setHeld(false); setInstruction("");
      const path = `/v/${encodeURIComponent(ventureId)}/device-work-orders/${id}`;
      if (!routeInChat(path)) window.location.assign(path);
    } catch {
      if (current()) setError(attempt.current ? uncertain : "Restart your local app, then open your venture and retry your build.");
    } finally { if (current()) { dispatch.current = false; setBusy(false); } }
  }
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const load = async (checkAttempt = false) => {
      try {
        await ensureSession();
        const subject = verifiedSessionSubject(), epoch = verifiedSessionEpoch();
        const current = () => !cancelled && !!subject && currentOwner({ epoch, subject });
        if (!current()) return;
        if (checkAttempt) await reconcileBuild(current);
        const result = await api(`/api/ventures/${encodeURIComponent(ventureId)}/device-work-orders`, {cache:"no-store", signal:AbortSignal.timeout(15_000)});
        if (!current()) return;
        const rows = (result.data as {orders?: unknown[]} | null)?.orders;
        if (!result.ok || !Array.isArray(rows)) {
          setHistoryError("Your build history could not be read. Open this venture in your desktop app, then choose Refresh builds.");
          return;
        }
        const next = rows.filter((row): row is NonNullable<typeof orders>[number] => {
          const saved = row as {id?: string; venture_id?: string; manifest?: {coding_loop_verification?: unknown; coding_verification?: unknown}};
          return typeof saved?.id === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(saved.id)
            && (saved.venture_id == null || saved.venture_id === ventureId)
            && (!saved.manifest || !!(saved.manifest.coding_loop_verification || saved.manifest.coding_verification));
        });
        setOrders(next);
        if (next.some(order => order.state === "claimed")) {
          timer = window.setTimeout(() => { if (!document.hidden) void load(); }, 2000);
        }
        setHistoryError("");
      } catch {
        if (!cancelled) setHistoryError("Your build history could not be read. Open this venture in your desktop app, then choose Refresh builds.");
      }
    };
    void load(refresh > 0);
    const changed = () => {
      attempt.current = null; dispatch.current = false;
      setHeld(false); setRetryReady(false); setRecovered(""); setError(""); setBusy(false); setInstruction("");
      setApps([]); setAppError(""); setModelBusy(false); setSavingId(""); setSaveNote(""); setOrders(null); setOpening(""); setRevision(null);
      setRefresh(value => value + 1);
    };
    window.addEventListener("supymem-session-changed", changed);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
      window.removeEventListener("supymem-session-changed", changed);
    };
  }, [ventureId, refresh, updates]);
  const current = apps.filter(app => !app.archived_idea);
  const versions = new Map(apps.map(app => [app.id, app.version]));
  const replaced = new Set(current.map(app => app.previous));
  const earlier = current.filter(app => replaced.has(app.id));
  const archived = apps.filter(app => app.archived_idea);
  const pastIdea = archived.some(app => app.id === revision?.id);
  const liveOrders: NonNullable<typeof orders> = [], pastOrders: NonNullable<typeof orders> = [];
  for (const order of orders ?? []) {
    if (["expired", "failed", "stopped", "cancelled", "completed"].includes(order.state)) pastOrders.push(order);
    else liveOrders.push(order);
  }
  function orderList(rows: NonNullable<typeof orders>) {
    return <ul>{rows.map(order => <li key={order.id}>
      <h2>{safeLoopText(order.title || order.manifest?.title || "Your saved build")}</h2>
      <p>{codingToolLabel((order.manifest?.coding_loop_verification || order.manifest?.coding_verification)?.provider || "")}: {
        order.state === "failed" ? "Build failed. Open your build to see what happened and how to retry."
          : order.state === "stopped" ? "Stopped. Open the result to check it." : order.state === "cancelled" ? "Cancelled"
          : order.state === "claimed" ? "Build in progress" : order.state === "waiting_for_device" ? "Waiting for your laptop"
          : order.state === "expired" ? "Expired. Request a new build when you are ready."
          : ["approved", "pending"].includes(order.state) ? "Ready to start" : "Open your build to check its status"}</p>
      <Link href={`/v/${encodeURIComponent(ventureId)}/device-work-orders/${encodeURIComponent(order.id)}`}>Open build</Link>
    </li>)}</ul>;
  }
  function appList(rows: typeof apps) {
    return <ul>{rows.map(app => {
      const parent = app.previous && versions.get(app.previous);
      const hold = app.founder_check && !app.founder_check.verified;
      return <li key={app.id}>
          <strong>{app.title} <small>#{app.version}{parent && " from #" + parent}{app.script && " · Local script"}</small></strong>
          <div>
            <button type="button" className={hold ? undefined : "primary"} disabled={!!savingId || !!opening} onClick={() => void openApp(app)}>
              {opening === app.id ? "Opening…" : "Open app"}
            </button>
            {!app.archived_idea && !app.script && <button type="button" className={hold ? "primary" : undefined} disabled={busy || held || revision?.id === app.id} onClick={() => {
              setRevision({id: app.id, title: app.title, version: app.version}); document.getElementById("app-brief")?.focus();
            }}>Revise</button>}
            <button type="button" disabled={!!savingId || !!opening} onClick={() => void saveApp(app)}>
              {savingId === app.id ? "Saving…" : "Download app and source"}
            </button>
          </div>
          {app.founder_check && <p className="app-result">
            <strong>{hold ? "Hold release" : "Your check passed"}</strong> · {app.founder_check.message}
          </p>}
          {app.check && <details className="app-check">
            <summary>{app.check.verified ? "Example passed · " + app.check.expected : "Example unverified · Review test"}</summary>
            {app.check.steps.length > 0 && <ol>{app.check.steps.map((step, n) => <li key={n}>{step}</li>)}</ol>}
            <p>{app.check.message}</p>
            {!app.archived_idea && <button type="button" disabled={busy} onClick={() => void replayExample(app.id)}>
              {checking === app.id ? "Checking in a fresh copy…" : "Run example again"}
            </button>}
            {!app.archived_idea && <small> Uses a clean copy. No model call or changes to your records.</small>}
          </details>}
        </li>;
    })}</ul>;
  }
  return <AppShell title="Your builds" ventureId={ventureId} subtitle="Build privately and download your work">
    <section className="local-builds" aria-label="Your local builds">
      <header>
        <button type="button" disabled={busy} onClick={() => { setError(""); setRefresh(value => value + 1); }}>Refresh builds</button>
      </header>
      {apps.length > 0 && <section aria-label="Browser apps">
        <h2>Private apps</h2>
        {appList(current.filter(app => !replaced.has(app.id)))}
        {earlier.length > 0 && <details className="app-history">
          <summary>Earlier versions ({earlier.length})</summary>{appList(earlier)}
        </details>}
        {archived.length > 0 && <details className="app-history">
          <summary>Earlier ideas ({archived.length})</summary>{appList(archived)}
        </details>}
        {saveNote && <p role="status">{saveNote}</p>}
        <p>Open a private preview in your browser. Saved records stay on this computer. Downloads include code and a deployment guide.</p>
      </section>}
      <section>
        <h2><label htmlFor="app-brief">{revision ? "Revise " + revision.title + " #" + revision.version : "Your app build request"}</label></h2>
        <textarea id="app-brief" rows={4} maxLength={12000} placeholder={revision ? "What should change?" : "What should the first version do?"} value={instruction} disabled={busy || held} onChange={event => setInstruction(event.target.value)} />
        <div>
          <button type="button" className="primary" disabled={busy || held || !canRevise || !instruction.trim()} onClick={() => void buildWithModel()}>
            {modelBusy ? "Building with your model…" : revision ? "Build new version" : "Build with my model"}
          </button>
          {revision ? <button type="button" disabled={busy} onClick={() => setRevision(null)}>Cancel revision</button> :
            <BuildWithTool refresh={refresh} locked={busy || held} retry={retryReady} onBuild={requestBuild}
              disabled={busy || (held && !retryReady) || !instruction.trim()} />}
        </div>
        {modelBusy && <p role="status">Building and checking one example in a private copy…</p>}
        <p>{pastIdea ? "This version belongs to an earlier idea. Choose a current app to revise with these instructions." :
          !canRevise ? "Waiting for the original version. Refresh builds or choose another app to revise." :
          revision ? "Your model receives this version’s code. The original stays intact. Use Back up data and Import data to move records." :
          "Your model can build a private, single-user app with your idea and request. Nothing is published."}</p>
      </section>
      <PilotPanel key={ventureId} ventureId={ventureId} apps={current} onRevision={id => {
        if (!versions.has(id)) setUpdates(n => n + 1);
      }} />
      {held && !busy && <p role="status">{retryReady ? "No saved build was found for this request. You can retry the same request without starting a duplicate." : "Choose Refresh builds to check whether your request was saved."}</p>}
      {recovered && <p role="status">Your build was saved. <Link href={`/v/${encodeURIComponent(ventureId)}/device-work-orders/${recovered}`}>Open your build</Link></p>}
      <ErrorNotice error={error} source="builds.local_request" />
      <ErrorNotice error={appError} source="builds.local_apps" />
      <ErrorNotice error={historyError} source="builds.local_history" />
      {!orders && !historyError && <p role="status">Loading your builds. If this takes longer, choose Refresh builds.</p>}
      {liveOrders.length > 0 && orderList(liveOrders)}
      {pastOrders.length > 0 && <details className="app-history">
        <summary>Past coding builds ({pastOrders.length})</summary>{orderList(pastOrders)}
      </details>}
    </section>
  </AppShell>;
}
