import { activityTimeMs, loopIterationLabel, safeLoopText, safeChangedFiles, type ChangedFile, type LoopEvent, type LoopIteration } from "@/lib/loopProgress";

export function LoopProgress({ maximum, events = [], iterations = [], files, compact = false, collapsed = false, live = false, now, onOpenActivity }: {
  maximum: number; events?: LoopEvent[]; iterations?: LoopIteration[]; files?: ChangedFile[];
  compact?: boolean; collapsed?: boolean; live?: boolean; now?: number; onOpenActivity?: () => void;
}) {
  const changed = safeChangedFiles(files);
  const latest = events.at(-1);
  const quietMinutes = latest && now ? Math.floor((now - activityTimeMs(latest.at)) / 60_000) : 0;
  const describe = (event: LoopEvent) => {
    const text = safeLoopText(event.text, 280);
    return /^Running:/i.test(text) ? "Your tool ran a command." : text;
  };
  const activity = events.length ? <ol aria-live="polite" aria-relevant="additions">
    {(collapsed ? events : events.slice(compact ? -5 : -50)).map((event, index) => <li key={`${event.at}:${index}`}>
      {describe(event)}
    </li>)}
  </ol> : <p role="status">Your tool has not sent an activity update yet. Keep this screen open to watch your build.</p>;
  const changedFiles = changed.length ? <ul>{changed.map(file => <li key={file.path}><code>{file.path}</code>{file.deleted ? " (removed)" : ""}</li>)}</ul>
      : <p>{files ? "No project files have changed yet. Keep watching for updates."
        : "Your tool has not reported changed files yet. Open your result folder to inspect the saved files."}</p>;
  const savedTries = <ol>
      {iterations.slice(0, maximum + 1).map(row => <li key={row.index}>
        <strong>{loopIterationLabel(row, maximum)}</strong>
        {row.summary && <p>{safeLoopText(row.summary, 280)}</p>}
        {row.diagnosis?.failures?.length ? <ul>{row.diagnosis.failures.slice(0, 10).map((failure, index) =>
          <li key={index}>{safeLoopText(typeof failure === "string" ? failure
            : failure && typeof failure === "object" && "message" in failure ? failure.message : "A check needs a fix. Review your saved result folder, then retry.")}</li>)}</ul> : null}
      </li>)}
    </ol>;
  return <section aria-label="Coding progress" style={{ overflowWrap: "anywhere" }}>
    {collapsed ? <>
      {live && <p role="status" aria-label="Latest coding update">
        {latest ? describe(latest) : "Waiting for the first update from your coding tool…"}
        {quietMinutes > 0 && <small> · Last update {quietMinutes} min ago</small>}
      </p>}
      <details><summary>Files changed</summary>{changedFiles}</details>
      <details><summary>Saved tries</summary>{iterations.length ? savedTries : <p>No tries have been saved yet. Choose Refresh build to check again.</p>}</details>
      <details onToggle={onOpenActivity && (event => { if (event.currentTarget.open) onOpenActivity(); })}>
        <summary>Full activity log</summary>{activity}</details>
    </> : <>
      {events.length > 0 && <h2>What's happening</h2>}{activity}
      {!compact && <><h2>Files changed</h2>{changedFiles}</>}
      {iterations.length > 0 && <><h2>Saved tries</h2>{savedTries}</>}
    </>}
  </section>;
}
