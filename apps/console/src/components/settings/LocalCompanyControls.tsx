"use client";

import { useEffect, useState } from "react";
import { api, verifiedSessionEpoch, verifiedSessionSubject } from "@/lib/client";
import { RoutinesSettings } from "@/components/settings/RoutinesSettings";
import { GodModeRequestCard } from "@/components/settings/GodModeRequestCard";
import { FounderStageCard } from "@/components/ventures/FounderStageCard";
import styles from "@/components/cockpit/cockpit.module.css";

export function GodModeDisclosure({ ventureId }: { ventureId: string }) {
  const [open, setOpen] = useState(false);
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>God mode access</summary>
    {open && <GodModeRequestCard ventureId={ventureId} className={styles.pulseCell} />}
  </details>;
}

type Company = { ventureId: string; workspaceId?: string };

export function LocalCompanyControls({ ventureId, workspaceId }: Company) {
  const [open, setOpen] = useState(false);
  const [version, setVersion] = useState(0);
  const actorId = verifiedSessionSubject();
  if (!actorId) return null;
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Company controls</summary>
    {open && <Controls key={version} ventureId={ventureId} workspaceId={workspaceId} actorId={actorId} />}
    {open && <button type="button" onClick={() => setVersion(value => value + 1)}>Refresh</button>}
  </details>;
}

function Controls({ ventureId, workspaceId, actorId }: Company & { actorId: string }) {
  const [workspace, setWorkspace] = useState<string | undefined | null>(workspaceId);
  const epoch = verifiedSessionEpoch();
  useEffect(() => {
    if (workspaceId) return;
    let active = true;
    const save = (id: string | null) => {
      if (active && actorId === verifiedSessionSubject() && epoch === verifiedSessionEpoch()) setWorkspace(id);
    };
    void api(`/api/ventures/${encodeURIComponent(ventureId)}`).then(response => {
      const id = (response.data as {workspace_id?: unknown} | null)?.workspace_id;
      save(response.ok && typeof id === "string" && id ? id : null);
    }).catch(() => save(null));
    return () => { active = false; };
  }, [actorId, epoch, ventureId, workspaceId]);
  if (!workspace) return <p role="status">{workspace === null ? "Company controls could not load. Choose Refresh to retry." : "Opening the company."}</p>;
  return <>
    <RoutinesSettings workspaceId={workspace} ventureId={ventureId} />
    <GodModeDisclosure ventureId={ventureId} />
    <FounderStageCard owner={{actorId, workspaceId: workspace, ventureId}} />
  </>;
}
