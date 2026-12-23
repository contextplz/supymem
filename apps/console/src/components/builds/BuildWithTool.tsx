"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ensureSession, verifiedSessionEpoch, verifiedSessionSubject } from "@/lib/client";
import { CODING_AGENTS, codingAgentState, macReportedTools } from "@/lib/codingAgents";

type Agent = (typeof CODING_AGENTS)[number];
type Choices = { epoch: number; agents: Agent[]; allowed: boolean };

export function BuildWithTool({ refresh, locked, retry, disabled, onBuild }: {
  refresh: number; locked: boolean; retry: boolean; disabled: boolean; onBuild: (provider: Agent["name"]) => void;
}) {
  const [choices, setChoices] = useState<Choices | null>();
  const [selected, setSelected] = useState<{ name: string; epoch: number }>();
  useEffect(() => {
    let active = true;
    setChoices(undefined);
    async function load() {
      const session = await ensureSession();
      if (!active) return;
      if (!session.ok || !verifiedSessionSubject()) throw new Error();
      const epoch = verifiedSessionEpoch();
      const config = await api("/api/ui-config");
      if (!active || epoch !== verifiedSessionEpoch()) return;
      const consent = (config.data as { coding_agents?: { consent?: Record<string, boolean> } } | null)?.coding_agents?.consent;
      if (!config.ok || !consent) throw new Error();
      const allowed = CODING_AGENTS.filter(agent => consent[agent.name] === true);
      if (!allowed.length) return setChoices({ epoch, agents: [], allowed: false });
      const response = await api("/api/local-tools/coding-agents", { cache: "no-store", signal: AbortSignal.timeout(15_000) });
      if (!active || epoch !== verifiedSessionEpoch()) return;
      const tools = macReportedTools((response.data as { tools?: unknown } | null)?.tools);
      if (!response.ok || !tools) throw new Error();
      const agents = allowed.filter(({ name }) => tools[name].connected === true && codingAgentState(tools[name]) === "Ready");
      setChoices({ epoch, agents, allowed: true });
    }
    void load().catch(() => { if (active) setChoices(null); });
    return () => { active = false; };
  }, [refresh]);

  if (choices === undefined) return <span role="status">Checking coding tools…</span>;
  if (!choices || choices.epoch !== verifiedSessionEpoch()) return <Link href="/settings/local#coding-tools">Check coding connections</Link>;
  const { epoch, agents } = choices;
  const tool = selected?.epoch === epoch ? agents.find(agent => agent.name === selected.name) : agents[0];
  if (!tool && locked && selected?.epoch === epoch) {
    const original = CODING_AGENTS.find(agent => agent.name === selected.name);
    if (original) return <Link href="/settings/local#coding-tools">Reconnect {original.label}</Link>;
  }
  if (!agents.length) return <Link href="/settings/local#coding-tools">{choices.allowed ? "Check coding connections" : "Connect a coding tool"}</Link>;
  return <>
    {(agents.length > 1 || !tool) && <select aria-label="Coding tool" value={tool?.name || ""} disabled={locked}
      onChange={event => setSelected({ name: event.target.value, epoch })}>
      {!tool && <option value="" disabled>Choose a connected tool</option>}
      {agents.map(agent => <option key={agent.name} value={agent.name}>{agent.label}</option>)}
    </select>}
    <button type="button" disabled={disabled || !tool} onClick={() => {
      if (disabled || !tool || epoch !== verifiedSessionEpoch()) return;
      setSelected({ name: tool.name, epoch });
      onBuild(tool.name);
    }}>{retry ? "Retry your build request" : tool ? "Build with " + tool.label : "Build with coding tool"}</button>
  </>;
}
