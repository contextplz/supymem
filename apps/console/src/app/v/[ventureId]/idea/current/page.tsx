"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/layout/AppShell";
import { api, ensureSession, verifiedSessionEpoch } from "@/lib/client";
import { apiFailure } from "@/lib/apiFailure";
import { shortTitle } from "@/lib/format";
import { ErrorNotice } from "@/components/primitives/ErrorNotice";
import { RelativeTime } from "@/components/primitives/RelativeTime";
import { prefillChat } from "@/lib/chatPrefill";
import { ChatAnchor } from "@/components/chat/ChatLink";
import styles from "./idea.module.css";

type Evidence = { text: string; href: string };
type Direction = {
  id: string; summary: string; created_at: string; source: string; changes: string[];
  reason: string; current: boolean; confirmed: boolean; evidence: Evidence[];
};
type MarketPlan = {
  state: "hold" | "explore" | "continue" | "pivot";
  plan: string; why: string; next: string; updated_at: string | null; evidence: Evidence[];
};
type IdeaReport = {
  venture_id?: string; page?: IdeaPage | null; updated_at?: string | null;
  history?: Direction[]; market_plan?: MarketPlan;
};
type Experiment = { name: string; source: string; status: string; result: string };
type IdeaPage = {
  summary?: string; problem?: string; goal?: string; offer?: string; confirmed?: boolean;
  customers?: { current?: string[]; alternatives?: string[] };
  open_questions?: string[]; experiments?: Experiment[]; what_changed?: string[];
  what_we_know?: Evidence[];
};
type IdeaRevision = { summary?: string; created_at?: string; structured?: Record<string, unknown> };

async function readConfirmedIdea(path: string, ventureId: string): Promise<IdeaRevision | null> {
  const listed = await api(`${path}/idea/sessions`);
  const items = (listed.data as { items?: { id: string; state: string }[] } | null)?.items;
  if (!listed.ok || !Array.isArray(items)) throw new Error("Couldn’t load your saved idea.");
  const latest = items.find(item => item && item.state !== "abandoned");
  if (latest?.state !== "confirmed") return null;
  if (typeof latest.id !== "string" || !latest.id) throw new Error("Couldn’t load your saved idea.");
  const detail = await api(`${path}/idea/sessions/${encodeURIComponent(latest.id)}`);
  const idea = detail.data as { id?: string; venture_id?: string; state?: string; current_revision?: IdeaRevision } | null;
  if (!detail.ok || idea?.id !== latest.id || idea.venture_id !== ventureId || idea.state !== "confirmed" || !idea.current_revision) {
    throw new Error("Couldn’t load your saved idea.");
  }
  return idea.current_revision;
}

function savedText(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() && !/^(unknown|none|n\/a|null)$/i.test(value.trim()) ? value : undefined;
}

function Section({ title, text, items, empty = "Not set yet", ask }: { title: string; text?: string; items?: string[]; empty?: string; ask?: { label: string; text: string } }) {
  const list = items || [];
  const placeholder = <p className="muted">{ask ? "Not set yet. " : empty}{ask && <button type="button" data-usage-control="chat_followup_action" onClick={() => prefillChat(ask.text)}>{ask.label}</button>}</p>;
  return (
    <div className={styles.field}>
      <h3>{title}</h3>
      {items ? (list.length ? <ul>{list.map((item) => <li key={item}>{item}</li>)}</ul> : placeholder)
        : savedText(text) ? <p>{text}</p> : placeholder}
    </div>
  );
}

function Sources({ items, ventureId }: { items?: Evidence[]; ventureId: string }) {
  if (!items?.length) return null;
  const prefix = `/v/${encodeURIComponent(ventureId)}/experiments?experiment_id=`;
  return <ul className={styles.sources}>{items.map(({ text, href }, index) => (
    <li key={index}>{href?.startsWith(prefix) && /^(?:[\w.-]|%[a-f0-9]{2})+$/i.test(href.slice(prefix.length))
      ? <ChatAnchor href={href}>{text}</ChatAnchor> : text}</li>
  ))}</ul>;
}

function Market({ plan, ventureId }: { plan: MarketPlan; ventureId: string }) {
  const label = { hold: "Hold", explore: "Explore", continue: "Continue", pivot: "Pivot" }[plan.state];
  return <section className={styles.market} aria-label="Market plan">
    <div className={styles.meta}><h3>Market plan</h3><span className={styles.tag}>{label}</span>
      {plan.updated_at && <RelativeTime iso={plan.updated_at} />}
    </div>
    <p className={styles.plan}>{plan.plan}</p>
    <dl className={styles.reasons}>
      {plan.next && <><dt>Next</dt><dd>{plan.next}</dd></>}
      {plan.why && <><dt>Why</dt><dd>{plan.why}</dd></>}
    </dl>
    <Sources items={plan.evidence} ventureId={ventureId} />
  </section>;
}

function Timeline({ history, ventureId }: { history: Direction[]; ventureId: string }) {
  return <section aria-labelledby="idea-history">
    <h3 id="idea-history">How the idea changed</h3>
    <ol className={styles.timeline}>{history.map(item => (
      <li key={item.id} aria-current={item.current ? "step" : undefined}>
        <div className={styles.meta}>
          {item.current && <span className={styles.tag}>Current</span>}
          <strong>{item.source}</strong>
          {item.created_at && <RelativeTime iso={item.created_at} />}
        </div>
        {!item.current && <p className={styles.previous}>{item.summary}</p>}
        {!!item.changes?.length && <ul>{item.changes.map((change, index) => <li key={index}>{change}</li>)}</ul>}
        {item.reason && <p>{item.reason}</p>}
        <Sources items={item.evidence} ventureId={ventureId} />
      </li>
    ))}</ol>
  </section>;
}

export default function CurrentIdeaPage() {
  const ventureId = String(useParams().ventureId || "");
  const scope = JSON.stringify([ventureId, verifiedSessionEpoch()]);
  const [report, setReport] = useState<Omit<IdeaReport, "page"> & { title: string; scope: string }>({title: "Idea", scope});
  const [saved, setSaved] = useState<IdeaPage | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [reading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    const reload = () => { live = false; setRefresh(value => value + 1); };
    if (typeof window !== "undefined") {
      window.addEventListener("focus", reload);
      window.addEventListener("supymem-session-changed", reload);
    }
    (async () => {
      setLoading(true); setError("");
      try {
        await ensureSession();
        if (!live) return;
        const path = `/api/ventures/${encodeURIComponent(ventureId)}`;
        const [ven, r] = await Promise.all([
          api(path).catch(() => null),
          api(`${path}/idea-page`).catch(() => null),
        ]);
        if (!live) return;
        const v = ven?.ok ? ven.data as { name?: string; raw_idea?: string } : null;
        const d = r?.ok ? r.data as IdeaReport : null;
        if (d?.venture_id && d.venture_id !== ventureId) throw new Error();
        // Older APIs lack history and need a separate lookup for the confirmed revision.
        const revision = d && !d.history && !d.market_plan ? await readConfirmedIdea(path, ventureId).catch(() => undefined) : null;
        if (!live) return;
        if (!d || (!d.page && revision === undefined)) {
          setError(r && !r.ok ? apiFailure(r, "loading your idea") : "Couldn’t load your idea. Try again.");
          return;
        }
        let page = d.page || null;
        if (revision) {
          const fields = revision.structured || {};
          const audience = savedText(fields.customer) || savedText(fields.audience);
          page = { ...page, confirmed: true, summary: savedText(revision.summary),
            problem: savedText(fields.problem),
            goal: savedText(fields.goal) || savedText(fields.desired_outcome),
            offer: savedText(fields.offer),
            customers: { ...page?.customers, current: audience ? [audience] : [] } };
        }
        const current = d.history?.find(item => item.current);
        if (current) page = { ...page, summary: current.summary, confirmed: current.confirmed };
        setSaved(page);
        setReport({scope, title: v ? shortTitle(v.name, v.raw_idea) : "Idea",
          history: d.history, market_plan: d.market_plan,
          updated_at: current?.created_at || revision?.created_at || d.updated_at});
      } catch {
        if (live) setError("Couldn’t load your idea. Try again.");
      } finally {
        if (live) setLoading(false);
      }
    })();
    return () => {
      live = false;
      if (typeof window !== "undefined") {
        window.removeEventListener("focus", reload);
        window.removeEventListener("supymem-session-changed", reload);
      }
    };
  }, [ventureId, scope, refresh]);

  const loading = reading || (!error && report.scope !== scope);
  const visible = report.scope === scope && !error;
  const page = visible ? saved : null;
  const customers = page?.customers || {};
  const history = visible ? report.history || [] : [];
  const plan = visible ? report.market_plan : undefined;
  const hasHistory = history.some(item => !item.current || item.changes?.length || item.reason || item.evidence?.length);
  return (
    <AppShell title={visible ? report.title : "Idea"} ventureId={ventureId}>
      <div className="chat-scroll">
        <div className={`chat-inner ${styles.page}`} aria-busy={loading}>
          {loading && !page && <div className="muted" role="status">Loading your idea…</div>}
          <ErrorNotice error={error} source="idea_page.error" as="div" className="panel-card" />
          {error && <button type="button" disabled={loading} onClick={() => setRefresh(value => value + 1)}>Try again</button>}
          {page && <section aria-label="Current direction">
            <div className={styles.meta}>
              <h2>Current direction</h2>
              {page.confirmed ? <span className={styles.tag}>Confirmed</span> : <span>Draft</span>}
              {report.updated_at && <RelativeTime iso={report.updated_at} />}
              {page.confirmed ? <button type="button" onClick={() => prefillChat("Correction: ")}>Edit</button>
                : <a data-chat-route-native href={`/v/${encodeURIComponent(ventureId)}/idea`}>Review draft</a>}
            </div>
            <p className={styles.summary}>{savedText(page.summary) || "Not set yet"}</p>
          </section>}
          {!loading && !error && !page && <div className="panel-card muted">You have no saved idea summary yet. <a data-chat-route-native href={`/v/${encodeURIComponent(ventureId)}/idea`}>Open Idea and describe what you want to build.</a></div>}
          {plan && <Market plan={plan} ventureId={ventureId} />}
          {hasHistory && <Timeline history={history} ventureId={ventureId} />}
          {page && <details className={styles.details} open={!plan && !hasHistory}>
            <summary>Idea details and experiments</summary>
            <div className={styles.fields}>
              <Section title={page.confirmed ? "Who it’s for" : "Target customers"} items={customers.current} ask={{label: "Tell Charlie the customers", text: "Help me describe who my idea is for. Ask me what is missing, then update my idea."}} />
              {!!customers.alternatives?.length && <Section title="Other customers considered" items={customers.alternatives} />}
              <Section title="Problem" text={page.problem} ask={{ label: "Tell Charlie the problem", text: "Help me describe the problem my idea solves. Ask me what is missing, then update my idea." }} />
              {(page.confirmed || savedText(page.goal)) && <Section title="Goal" text={page.goal} />}
              <Section title="Current offer" text={page.offer} ask={{ label: "Tell Charlie the offer", text: "Help me describe my current offer. Ask me what is missing, then update my idea." }} />
              <Section title="Open questions" items={page.open_questions} empty="None saved." />
              {(!plan?.evidence?.length || !!page.what_we_know?.length) && <div className={styles.field}>
                <h3>What we know</h3>
                {!page.what_we_know?.length && <p className="muted">No experiment results yet.</p>}
                <Sources items={page.what_we_know} ventureId={ventureId} />
              </div>}
              {(!plan?.evidence?.length || !!page.experiments?.length) && <div className={styles.field}>
                <h3>Experiments</h3>
                {!page.experiments?.length && <p className="muted">None yet.</p>}
                {page.experiments?.map(e => (
                  <div key={`${e.source}:${e.name}`}>
                    <div className="kv-label">{e.status} · {e.source}</div>
                    <div>{e.name}</div>
                    {savedText(e.result) && <p className="muted">Result: {e.result}</p>}
                  </div>
                ))}
              </div>}
              <Section title="What changed recently" items={page.what_changed} empty="Nothing new since the last update." />
            </div>
          </details>}
        </div>
      </div>
    </AppShell>
  );
}
