export type Rule = { field: string; op: ">=" | "<="; value: number };
export type Criteria = { goal: string; sample_size: number; days: number; rules: Rule[] };
export type AppChoice = { id: string; title: string; version?: number; archived_idea?: boolean; script?: boolean };
type Decision = "pass" | "hold" | "incomplete";
type Trial = {
  id: string; checked_at: string; file: string; decision: Decision; counts: Record<string, number>;
  verdict?: string;
  summary: string; regression: boolean; revision_note: string; cost_usd: number;
  revision_status: "none" | "pending" | "running" | "ready" | "blocked";
  revision: (AppChoice & {check?: { verified: boolean; message: string }}) | null;
};
type Watch = Criteria & {
  watch_id: string; state: "watching" | "paused" | "stopped" | "expired";
  rehearsal?: boolean;
  conversation_id?: string | null;
  history: Trial[]; decision: Decision | "waiting"; remaining_usd: number; revise_id: string | null;
  daily_budget_usd: number; next_check_at: string | null; expires_at: string; folder: string;
};
export type Pilot = Watch | { state: "inactive"; watch_id: null; history: []; decision: "waiting" };

export function verdict(trial?: Pick<Trial, "decision" | "verdict">) {
  if (!trial) return "Waiting for results";
  return trial.verdict ?? {pass: "Targets met", hold: "Hold release", incomplete: "Evidence missing"}[trial.decision];
}
export const readable = (field: string) => field.replaceAll("_", " ");

// A proposal can populate observable criteria only. The founder selects any app and spending limit.
export function proposal(value: unknown): Criteria | undefined {
  const candidate = value as Partial<Criteria> | null;
  if (!candidate || typeof candidate.goal !== "string" || !Number.isInteger(candidate.sample_size)
      || !Number.isInteger(candidate.days) || !Array.isArray(candidate.rules)
      || candidate.rules.length < 1 || candidate.rules.length > 8 || !candidate.rules.every(rule =>
        typeof rule?.field === "string" && [">=", "<="].includes(rule.op) && Number.isInteger(rule.value))) return;
  return {goal: candidate.goal, sample_size: candidate.sample_size!, days: candidate.days!,
    rules: candidate.rules.map(({field, op, value}) => ({field, op, value}))};
}

export function readCriteria(form: FormData, conversation?: string | null) {
  const names = form.getAll("field").map(name => String(name).trim().toLowerCase().replace(/\s+/g, "_"));
  if (names.some(name => !/^[a-z][a-z0-9_]{0,47}$/.test(name) || ["id", "evidence"].includes(name))
      || new Set(names).size !== names.length) {
    throw Error("Give each check a different short name. Start with a letter and use letters, spaces and numbers.");
  }
  const size = Number(form.get("sample_size"));
  const limits = form.getAll("limit"), directions = form.getAll("direction");
  const rules = names.map((field, index) => {
    const op = directions[index] === "<=" ? "<=" : ">=";
    const value = Number(limits[index]);
    if (!Number.isInteger(value) || value < 0 || value > size || value === (op === "<=" ? size : 0))
      throw Error("Choose a target that can both pass and fail with this many participants.");
    return { field, op, value };
  });
  const app = form.get("revise_id");
  return { goal: String(form.get("goal") || "").trim(), sample_size: size, rules, days: Number(form.get("days")),
    ...(conversation && {conversation_id: conversation}),
    ...(app && {revise_id: app, daily_budget_usd: Number(form.get("daily_budget_usd"))}) };
}

export function readTrial(form: FormData, criteria: Criteria) {
  const distinct = new Set<string>();
  return Array.from({length: criteria.sample_size}, (_, i) => {
    const evidence = String(form.get("evidence-" + i) || "").trim();
    const key = evidence.toLowerCase().replace(/\s+/g, " ");
    if (!key || distinct.has(key)) throw Error("Add a distinct observation or source for each participant.");
    distinct.add(key);
    const observations = criteria.rules.map(({field}) => {
      const answer = form.get(i + "-" + field);
      if (answer !== "yes" && answer !== "no") throw Error("Choose Yes or No for each observation.");
      return [field, answer === "yes"] as const;
    });
    return {id: String(i + 1), evidence, ...Object.fromEntries(observations)};
  });
}

type DraftStorage = Pick<Storage, "getItem" | "setItem" | "removeItem"> | null;
export type TrialEntry = {key: string; values: Record<string, string>; pending: boolean; stored: boolean};

export function trialKey(subject: string | null, venture: string, watch: string | null) {
  if (!subject || !venture || !watch) return null;
  return "supymem.pilot.v1:" + [subject, venture, watch].map(encodeURIComponent).join(":");
}

// Keep only observation fields from this watch. Missing answers stay missing.
function trialValues(criteria: Criteria, get: (name: string) => unknown) {
  const values: Record<string, string> = {};
  for (let i = 0; i < criteria.sample_size; i++) {
    const evidence = get("evidence-" + i);
    if (typeof evidence === "string" && evidence && evidence.length <= 800) values["evidence-" + i] = evidence;
    for (const {field} of criteria.rules) {
      const name = i + "-" + field, value = get(name);
      if (value === "yes" || value === "no") values[name] = value;
    }
  }
  return values;
}

export function loadTrialEntry(storage: DraftStorage, key: string | null, criteria: Criteria): TrialEntry | undefined {
  if (!key || !storage) return;
  try {
    const saved = JSON.parse(storage.getItem(key) || "null");
    if (!saved?.values) return;
    const values = trialValues(criteria, name => saved.values[name]);
    if (Object.keys(values).length) return {key, values, pending: saved.pending === true, stored: true};
  } catch { /* Storage can be blocked or a previous write damaged. */ }
}

export function saveTrialEntry(storage: DraftStorage, key: string, criteria: Criteria, form: FormData, pending = false): TrialEntry {
  const values = trialValues(criteria, name => form.get(name));
  try {
    if (Object.keys(values).length) storage?.setItem(key, JSON.stringify({values, pending}));
    else storage?.removeItem(key);
    return {key, values, pending, stored: !!storage};
  } catch {
    return {key, values, pending, stored: false};
  }
}

export function clearTrialEntry(storage: DraftStorage, {key, values, pending}: TrialEntry) {
  // A late response must not erase edits from another open panel.
  try {
    if (storage?.getItem(key) === JSON.stringify({values, pending})) storage.removeItem(key);
  } catch { /* A denied storage operation must not turn a saved trial into a retry. */ }
}
