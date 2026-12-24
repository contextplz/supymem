import { test } from "node:test";
import assert from "node:assert/strict";
import { clearTrialEntry, loadTrialEntry, proposal, readCriteria, readTrial, saveTrialEntry, trialKey, verdict } from "./pilot.ts";

const request = {goal:"Check onboarding", sample_size: 2, days: 7,
  rules:[{field:"finished_alone", op:">=" as const, value:2}, {field:"wrong_path", op:"<=" as const, value:0}]};

test("the pilot heading and history use the server's rehearsal verdict", () => {
  assert.equal(verdict({decision:"pass", verdict:"Rehearsal passed"}), "Rehearsal passed");
  assert.equal(verdict({decision:"hold", verdict:"Rehearsal missed a target"}), "Rehearsal missed a target");
  assert.equal(verdict({decision:"hold"}), "Hold release");
  assert.equal(verdict(), "Waiting for results");
});

test("reviewing a suggested pilot cannot opt the founder into spending", () => {
  assert.deepEqual(proposal({...request, revise_id:"doc_a", daily_budget_usd:25}), request);
  assert.equal(proposal({...request, rules:[{}]}), undefined);
  const form=new FormData();
  for (const [name,value] of Object.entries(request)) if(name!=="rules") form.append(name, String(value));
  for(const rule of request.rules) {
    form.append("field", rule.field.replaceAll("_", " "));
    form.append("limit", String(rule.value)); form.append("direction", rule.op);
  }
  form.set("daily_budget_usd","1.50");
  assert.deepEqual(readCriteria(form), request);
  form.set("revise_id","doc_selected");
  assert.deepEqual(readCriteria(form,"cnv_private"), {...request, conversation_id:"cnv_private", revise_id:"doc_selected", daily_budget_usd:1.5});
  form.set("sample_size", "1");
  assert.throws(() => readCriteria(form), /target/);
});

test("a skipped answer cannot satisfy a zero-error threshold and duplicate sources stay out", () => {
  const form = new FormData();
  for(let i=0;i<2;i++) {
    form.set("evidence-"+i, "Session " + (i+1));
    form.set(i+"-finished_alone","yes");
  }
  form.set("0-wrong_path","no");
  assert.throws(() => readTrial(form,request), /Yes or No/);
  form.set("1-wrong_path","yes");
  assert.deepEqual(readTrial(form, request), [
    {id:"1", evidence:"Session 1", finished_alone:true, wrong_path:false},
    {id:"2", evidence:"Session 2", finished_alone:true, wrong_path:true},
  ]);
  form.set("evidence-1"," session   1");
  assert.throws(() => readTrial(form,request), /distinct/);
});

test("a partial entry survives reload for just this owner, venture and watch, with no guessed answers", () => {
  const key = trialKey("usr_owner", "ven_1", "watch_a")!;
  const store = new Map<string, string>();
  const storage = { getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => { store.set(key, value); }, removeItem: (key: string) => { store.delete(key); } };
  const form = new FormData();
  form.set("evidence-0", "Private replay 42");
  form.set("0-finished_alone", "no");
  form.set("0-wrong_path", "unknown");
  form.set("other", "keep out");
  const entry = saveTrialEntry(storage, key, request, form);
  assert.deepEqual(entry.values, {"evidence-0": "Private replay 42", "0-finished_alone": "no"});
  assert.deepEqual(loadTrialEntry(storage, key, request), entry);
  assert.equal(trialKey(null, "ven_1", "watch_a"), null);
  for (const other of [trialKey("usr_guest", "ven_1", "watch_a"), trialKey("usr_owner", "ven_2", "watch_a"),
    trialKey("usr_owner", "ven_1", "watch_b"), null]) {
    assert.equal(loadTrialEntry(storage, other, request), undefined);
  }
  clearTrialEntry(storage, entry);
  assert.equal(store.size, 0);
});

test("an interrupted send stays uncertain and an older receipt cannot clear newer edits", () => {
  const key = trialKey("usr_owner", "ven_1", "watch_a")!;
  let saved: string | null = null;
  const storage = { getItem: () => saved, setItem: (_: string, value: string) => { saved = value; }, removeItem: () => { saved = null; } };
  const form = new FormData();
  for (const i of [0, 1]) {
    form.set("evidence-" + i, "Session " + i);
    form.set(i + "-finished_alone", "yes");
    form.set(i + "-wrong_path", "no");
  }
  const pending = saveTrialEntry(storage, key, request, form, true);
  assert.equal(loadTrialEntry(storage, key, request)?.pending, true);
  form.set("evidence-0", "Revised observation");
  const updated = saveTrialEntry(storage, key, request, form);
  clearTrialEntry(storage, pending);
  assert.deepEqual(loadTrialEntry(storage, key, request), updated);
  clearTrialEntry(storage, updated);
  assert.equal(saved, null);
  assert.equal(loadTrialEntry({...storage, getItem: () => "not JSON"}, key, request), undefined);
  assert.equal(saveTrialEntry(null, key, request, form).values["evidence-0"], "Revised observation");
});
