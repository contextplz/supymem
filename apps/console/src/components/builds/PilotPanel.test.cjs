const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");
const { renderToStaticMarkup } = require("react-dom/server");
const ts = require("typescript");
const { readable } = require("./pilot.ts");

test("each observation has a named, required radio pair and restores only explicit answers", () => {
  const source = readFileSync(__dirname + "/PilotPanel.tsx", "utf8");
  const form = source.slice(source.indexOf("function TrialForm("));
  const { outputText } = ts.transpileModule(form + "\nexport { TrialForm };", {compilerOptions: {
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS,
  }});
  const exports = {};
  runInNewContext(outputText, {require, exports, readable, styles: {}});
  const criteria = {sample_size: 5, rules: [{field: "finished_alone"}, {field: "wrong_path"}]};
  const render = (values, pending = false, rehearsal = false) => renderToStaticMarkup(exports.TrialForm({
    criteria: {...criteria, rehearsal}, entry: {values, pending, stored: true}, submit: () => {}, change: () => {},
  }));
  const empty = render({});
  assert.doesNotMatch(empty, /<select| checked/);
  assert.equal(empty.match(/type="radio"/g).length, 20);
  for (let i = 0; i < 5; i++) for (const {field} of criteria.rules) {
    assert.ok(empty.includes('aria-label="' + readable(field) + " for person " + (i + 1) + '"'));
    const radios = empty.match(/<input [^>]+>/g).filter(tag => tag.includes('name="' + i + "-" + field + '"'));
    assert.equal(radios.length, 2);
    assert.ok(radios.every(tag => tag.includes("required")));
    assert.match(radios[0], /value="yes"/);
    assert.match(radios[1], /value="no"/);
  }
  const restored = render({"evidence-2": "Replay <3>", "2-wrong_path": "no"}, true);
  assert.match(restored, /Replay &lt;3&gt;/);
  assert.equal(restored.match(/ checked/g).length, 1);
  const selected = restored.match(/<input [^>]+>/g).find(tag => tag.includes(" checked"));
  assert.match(selected, /name="2-wrong_path"/);
  assert.match(selected, /value="no"/);
  assert.match(restored, /Submission unconfirmed/);
  assert.match(restored, /Retry this trial/);
  const practice = render({}, false, true);
  assert.match(practice, /Simulated case 5/);
  assert.doesNotMatch(practice, /person \d/i);
  assert.equal(practice.match(/type="radio"/g).length, 20);
});

test("the pilot offers only current-idea apps and preserves version labels shared with Builds", () => {
  const source = readFileSync(__dirname + "/PilotPanel.tsx", "utf8");
  const form = source.slice(source.indexOf("function SetupForm("), source.indexOf("function TrialForm("));
  const { outputText } = ts.transpileModule(form + "\nexport { SetupForm };", {compilerOptions: {
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS,
  }});
  const exports = {};
  runInNewContext(outputText, {require, exports, readable, styles: {}, useState: value => [typeof value === "function" ? value() : value],
    useRef: value => ({current: value})});
  const view = apps => renderToStaticMarkup(exports.SetupForm({apps, submit() {}}));
  const current = {id:"doc_b",title:"Invoices"};
  const older = {id:"doc_a",title:"Scheduling", archived_idea:true};
  assert.doesNotMatch(view([current,older]), /Scheduling/);
  assert.doesNotMatch(view([older]), /revise_id/);
  assert.match(view([current,older]), /Invoices #2/);
  assert.match(view([{...current, version:8}]), /Invoices #8/);
});

test("an open form catches up on wake and idle without losing drafts or notifying on unchanged reads", async () => {
  const pilot = require("./pilot.ts");
  const window = new EventTarget(), document = new EventTarget(), timers = new Map();
  window.setInterval = (fn, ms) => { timers.set(ms, fn); return ms; };
  window.clearInterval = ms => timers.delete(ms);
  window.setTimeout = window.setInterval;
  window.clearTimeout = window.clearInterval;
  document.hidden = false;
  const compile = (file, load = require) => {
    const code = ts.transpileModule(readFileSync(__dirname + "/" + file, "utf8"), {compilerOptions: {
      target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS,
    }}).outputText;
    const exports = {};
    runInNewContext(code, {exports, require: load, window, document, queueMicrotask, AbortSignal});
    return exports;
  };
  const activity = compile("../../lib/activityRefresh.ts");
  const state = [], effects = [], calls = [];
  let cursor, changes = 0, revisions = 0;
  const same = (a, b) => a && b.every((item, index) => a[index] === item);
  const hooks = {
    useState(initial) {
      const i = cursor++;
      if (!(i in state)) state[i] = initial;
      return [state[i], value => { state[i] = typeof value === "function" ? value(state[i]) : value; }];
    },
    useRef(initial) { return state[cursor++] ??= {current: initial}; },
    useCallback(fn, deps) {
      const i = cursor++;
      if (!same(state[i]?.deps, deps)) state[i] = {deps, fn};
      return state[i].fn;
    },
    useEffect(fn, deps) {
      const i = cursor++;
      if (!same(state[i]?.deps, deps)) effects.push(() => { state[i]?.cleanup?.(); state[i] = {deps, cleanup: fn()}; });
    },
  };
  let watch = {watch_id: "w1", conversation_id: "chat_a", state: "watching", goal: "Check setup", decision: "waiting", history: [],
    sample_size: 1, rules: [{field: "finished", op: ">=", value: 1}], expires_at: "2026-12-30T01:00:00Z"};
  const storage = {getItem: () => JSON.stringify({values: {"evidence-0": "Saved observation", "0-finished": "no"}})};
  const client = {verifiedSessionSubject: () => "usr_test", verifiedSessionEpoch: () => 1,
    ensureSession: async () => ({ok: true}), api: async (url, init) => {
      calls.push({url, init});
      return {ok: !!watch, data: watch};
    }};
  const modules = {"react": hooks, "@/lib/client": client, "@/lib/activityRefresh": activity, "./pilot": pilot,
    "@/lib/localMode": {isLocalConsole: () => true}, "@/lib/chatComposer": {draftStorage: () => storage},
    "@/components/primitives/ErrorNotice": {ErrorNotice: () => null}, "@/components/chat/ChatLink": {ChatAnchor: "a"},
    "./PilotPanel.module.css": {default: {}}};
  const {PilotPanel} = compile("PilotPanel.tsx", id => modules[id] ?? require(id));
  let inline = true;
  const render = async () => {
    await new Promise(resolve => setImmediate(resolve));
    cursor = 0;
    const view = PilotPanel({ventureId: "ven_api", inline, conversationId: "chat_a",
      onChange: () => changes++, onRevision: () => revisions++});
    effects.splice(0).forEach(fn => fn());
    return renderToStaticMarkup(view);
  };
  await render();
  assert.match(await render(), /Saved observation/);
  assert.equal(changes, 0);
  // A restored draft may now contain unsaved edits. Background reads must keep it in memory.
  storage.getItem = () => null;
  const initial = watch;
  watch = null;
  window.dispatchEvent(new Event("focus"));
  assert.match(await render(), /Saved observation/);
  document.hidden = true;
  document.dispatchEvent(new Event("visibilitychange"));
  await render();
  assert.equal(timers.size, 0);
  watch = {...initial, decision: "pass", history: [
    {id: "second", decision: "pass", counts: {finished: 1}, revision_status: "none"},
    {id: "first", decision: "hold", counts: {finished: 0}, revision_status: "ready",
      revision_note: "A private draft is ready.", revision: {id: "doc_saved", title: "Setup helper"}}]};
  document.hidden = false;
  document.dispatchEvent(new Event("visibilitychange"));
  window.dispatchEvent(new Event("focus"));
  const ready = await render();
  assert.match(ready, /Trial history \(2\)/);
  assert.match(ready, /A private draft is ready/);
  assert.match(ready, /View Setup helper in Builds/);
  assert.match(ready, /Saved observation/);
  assert.equal(changes, 1);
  assert.equal(revisions, 1);
  watch = {...watch, next_check_at: "2026-12-24T00:00:00Z"};
  timers.get(30000)();
  const refreshed = await render();
  assert.match(refreshed, /Watching for results/);
  assert.doesNotMatch(refreshed, /Next check/);
  assert.equal(changes, 1);
  watch = {...watch, history: [{...watch.history[0], revision_status: "blocked"}, watch.history[1]]};
  timers.get(30000)();
  await render();
  assert.equal(changes, 2);
  assert.equal(revisions, 1);
  watch = {...watch, state: "paused"};
  timers.get(30000)();
  assert.doesNotMatch(await render(), /Saved observation/);
  watch = {...watch, state: "watching"};
  window.dispatchEvent(new Event("online"));
  assert.match(await render(), /Saved observation/);
  assert.equal(changes, 2);
  watch = {...watch, watch_id: "w2", conversation_id: "chat_b", history: [{...watch.history[0], id: "other"}]};
  timers.get(30000)();
  assert.doesNotMatch(await render(), /Saved observation/);
  assert.equal(changes, 2);
  assert.equal(calls.length, 8);
  assert.ok(calls.every(({url, init}) => url.endsWith("/pilot") && !init?.method));
  state.forEach(item => item?.cleanup?.());
  assert.equal(timers.size, 0);
  // On the Builds page the pilot is normally collapsed. An approved fix still has to appear there.
  state.length = 0;
  inline = false;
  window.location = {hash:""};
  watch = {...initial, revise_id:"doc_base"};
  await render();
  assert.match(await render(), /aria-expanded="false"/);
  assert.ok(timers.has(30000));
  watch = {...watch, history:[{id:"trial_new", decision:"hold", revision_status:"ready",
    revision:{id:"doc_new",title:"Improved setup"}}]};
  timers.get(30000)(); await render();
  assert.equal(revisions, 2);
  watch = {state:"inactive", history:[]};
  timers.get(30000)(); await render();
  assert.equal(timers.size, 0);
  state.forEach(item => item?.cleanup?.());
});
