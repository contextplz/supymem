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

function LocalBuildWorkspace({ ventureId }: { ventureId: string }) {
  const owner = useRef(ventureId), dispatch = useRef(false);
  const attempt = useRef<{ id: string; epoch: number; subject: string } | null>(null);
  const modelPath = `/api/ventures/${encodeURIComponent(ventureId)}/model-apps`;
  const [apps, setApps] = useState<{id: string; title: string}[]>([]);
  const [modelBusy, setModelBusy] = useState(false);
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false), [held, setHeld] = useState(false);
  const [orders, setOrders] = useState<Array<{id: string; state: string; title?: string; manifest?: {
    title: string; coding_loop_verification?: {provider: string; phase?: string};
    coding_verification?: {provider: string} } }> | null>(null);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [retryReady, setRetryReady] = useState(false);
  const [recovered, setRecovered] = useState("");
  const [refresh, setRefresh] = useState(0);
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
    if (!instruction.trim() || dispatch.current || held) return;
    const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
    if (!scope.subject || !currentOwner(scope)) return;
    dispatch.current = true;
    setBusy(true); setModelBusy(true); setError("");
    try {
      const result = await api(modelPath, { method: "POST", body: JSON.stringify({ prompt: instruction.trim() }) });
      if (!currentOwner(scope)) return;
      if (!result.ok) {
        const detail = (result.data as {detail?: unknown} | null)?.detail;
        setError(typeof detail === "string" ? detail : "Check your model and spending limit in Settings. Refresh builds before retrying.");
        return;
      }
      setInstruction("");
      setRefresh(value => value + 1);
    } catch {
      if (currentOwner(scope)) setError("Refresh builds to check whether your app was saved before retrying.");
    } finally {
      if (currentOwner(scope)) { dispatch.current = false; setBusy(false); setModelBusy(false); }
    }
  }
  useEffect(() => {
    let active = true;
    void ensureSession().then(async () => {
      if (!active) return;
      const scope = { epoch: verifiedSessionEpoch(), subject: verifiedSessionSubject() };
      const result = await api(modelPath);
      if (!active || !currentOwner(scope)) return;
      if (result.ok && Array.isArray(result.data)) setApps(result.data);
      else setError("Couldn’t load your browser apps. Choose Refresh builds.");
    }).catch(() => { if (active) setError("Couldn’t load your browser apps. Choose Refresh builds."); });
    return () => { active = false; };
  }, [modelPath, refresh]);
  async function requestBuild() {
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
      attempt.current = { id, epoch, subject }; setHeld(true); setRetryReady(false);
      const result = await api("/api/coding/dispatch", {method: "POST", body: JSON.stringify({venture_id: ventureId, prompt: instruction.trim(), kind: "product", order_id: id})});
      if (!current()) return;
      if (!result.ok) {
        const refused = [400, 401, 402, 403, 409, 422, 423, 429].includes(result.status);
        if (!retry && refused) { attempt.current = null; setHeld(false); }
        const setup = (result.data as {detail?: {message?: unknown}} | null)?.detail?.message;
        setError(!refused ? uncertain : apiErrorCode(result) === "build_tool_needs_setup"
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
    let cancelled = false, loading = false;
    const load = async (checkAttempt = false) => {
      if (loading) return;
      loading = true;
      try {
        await ensureSession();
        const subject = verifiedSessionSubject(), epoch = verifiedSessionEpoch();
        const current = () => !cancelled && !!subject && currentOwner({ epoch, subject });
        if (!current()) return;
        if (checkAttempt) await reconcileBuild(current);
        const result = await api(`/api/ventures/${encodeURIComponent(ventureId)}/device-work-orders`);
        if (!current()) return;
        const rows = (result.data as {orders?: unknown[]} | null)?.orders;
        if (!result.ok || !Array.isArray(rows)) {
          setHistoryError("Your build history could not be read. Open this venture in your desktop app, then choose Refresh builds.");
          return;
        }
        setOrders(rows.filter((row): row is NonNullable<typeof orders>[number] => {
          const saved = row as {id?: string; venture_id?: string; manifest?: {coding_loop_verification?: unknown; coding_verification?: unknown}};
          return typeof saved?.id === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(saved.id)
            && (saved.venture_id == null || saved.venture_id === ventureId)
            && (!saved.manifest || !!(saved.manifest.coding_loop_verification || saved.manifest.coding_verification));
        }));
        setHistoryError("");
      } catch {
        if (!cancelled) setHistoryError("Your build history could not be read. Open this venture in your desktop app, then choose Refresh builds.");
      } finally { loading = false; }
    };
    void load(refresh > 0);
    const timer = window.setInterval(() => void load(), 2000);
    const changed = () => {attempt.current = null; dispatch.current = false; setHeld(false); setRetryReady(false); setRecovered(""); setError(""); setBusy(false); setInstruction(""); setApps([]); setModelBusy(false); setSavingId(""); setSaveNote(""); setOrders(null); setRefresh(value => value + 1);};
    window.addEventListener("supymem-session-changed", changed);
    return () => { cancelled = true; window.clearInterval(timer); window.removeEventListener("supymem-session-changed", changed); };
  }, [ventureId, refresh]);
  return <AppShell title="Your builds" ventureId={ventureId} subtitle="Build privately and download your work">
    <section className="local-builds" aria-label="Your local builds">
      <header><Link href={`/v/${encodeURIComponent(ventureId)}`}>← Venture chat</Link>
        <button type="button" disabled={busy} onClick={() => { setError(""); setRefresh(value => value + 1); }}>Refresh builds</button>
      </header>
      {apps.length > 0 && <section aria-label="Browser apps">
        <h2>Browser apps</h2>
        <ul>{apps.map(app => <li key={app.id}>
          <strong>{app.title}</strong>
          <button type="button" disabled={!!savingId} onClick={() => void saveApp(app)}>
            {savingId === app.id ? "Saving…" : "Download app and source"}
          </button>
        </li>)}</ul>
        {saveNote && <p role="status">{saveNote}</p>}
        <p>Unzip and review index.html before opening it. Reloading clears the app’s data. README.txt explains how to publish on your own account.</p>
      </section>}
      <section>
        <h2><label htmlFor="app-brief">Your app build request</label></h2>
        <textarea id="app-brief" rows={4} maxLength={12000} placeholder="What should the first version do?" value={instruction} disabled={busy || held} onChange={event => setInstruction(event.target.value)} />
        <div>
          <button type="button" className="primary" disabled={busy || held || !instruction.trim()} onClick={() => void buildWithModel()}>
            {modelBusy ? "Building with your model…" : "Build with my model"}
          </button>
          <button type="button" disabled={busy || (held && !retryReady) || !instruction.trim()} onClick={() => void requestBuild()}>{retryReady ? "Retry your build request" : "Build with your coding tool"}</button>
        </div>
        {modelBusy && <p role="status">Writing the app and preparing your source files…</p>}
        <p>Your model uses your saved idea and request to make an offline browser prototype. For a larger project, <Link href="/settings/local#coding-tools">Connect your coding tool</Link>. Nothing is published automatically.</p>
      </section>
      {held && !busy && <p role="status">{retryReady ? "No saved build was found for this request. You can retry the same request without starting a duplicate." : "Choose Refresh builds to check whether your request was saved."}</p>}
      {recovered && <p role="status">Your build was saved. <Link href={`/v/${encodeURIComponent(ventureId)}/device-work-orders/${recovered}`}>Open your build</Link></p>}
      <ErrorNotice error={error} source="builds.local_request" />
      <ErrorNotice error={historyError} source="builds.local_history" />
      {orders === null ? <p role="status">Loading your builds. If this takes longer, choose Refresh builds.</p>
        : orders.length === 0 ? <p>No connected tool builds yet.</p>
        : <ul>{orders.map(order => <li key={order.id}>
          <h2>{safeLoopText(order.title || order.manifest?.title || "Your saved build")}</h2>
          <p>{codingToolLabel((order.manifest?.coding_loop_verification || order.manifest?.coding_verification)?.provider || "")}: {
            order.state === "failed" ? "Build failed. Open your build to see what happened and how to retry."
              : order.state === "stopped" ? "Stopped; open your result to check it" : order.state === "cancelled" ? "Cancelled"
              : order.state === "claimed" ? "Build in progress" : order.state === "waiting_for_device" ? "Waiting for your laptop"
              : order.state === "expired" ? "Expired; request a new build when you are ready"
              : ["approved", "pending"].includes(order.state) ? "Ready to start" : "Open your build to check its status"}</p>
          <Link href={`/v/${encodeURIComponent(ventureId)}/device-work-orders/${encodeURIComponent(order.id)}`}>Watch build and open result</Link>
        </li>)}</ul>}
    </section>
  </AppShell>;
}
