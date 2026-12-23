const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const code = ts.transpileModule(readFileSync(join(__dirname, "BrowserDraft.tsx"), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
}).outputText;

function setup(platform = "MacIntel", venture = {}, clipboard, respond) {
  const hooks = [], calls = [], exports = {};
  let cursor, current = null, available = true, timer;
  const react = {
    useState(value) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = value;
      return [hooks[i], next => { hooks[i] = next; }];
    },
    useRef(value) { return hooks[cursor++] ??= { current: value }; },
    useEffect(fn, deps) {
      const i = cursor++;
      if (hooks[i] && deps.every((value, j) => hooks[i].deps[j] === value)) return;
      hooks[i]?.cleanup?.();
      hooks[i] = { deps, cleanup: fn() };
    },
  };
  const api = async (path, init) => {
    calls.push([path, init.method || "GET", init.body && JSON.parse(init.body)]);
    if (respond) return respond(path, init);
    if (init.method === "POST") current = {
      id: "draft/1", state: path.endsWith("/stop") ? "closed" : "ready",
      message: "Review answers", answers: [{ label: "Name", value: "Garden tools", evidence: "Garden tools for growers" }, { label: "Market", value: "Growers" }], filled: ["Name", "Market"], skipped: ["Email"],
    };
    return available ? { ok: true, data: current } : { ok: false, data: { detail: "Open a real venture with your own model to draft a form." } };
  };
  const ErrorNotice = ({ error, source }) => ({ type: "p", props: { role: "alert", source, children: error } });
  const modules = { "@/components/primitives/ErrorNotice": { ErrorNotice }, react, "react/jsx-runtime": require("react/jsx-runtime"), "@/lib/client": { api }, "./BrowserDraft.module.css": { default: {} } };
  vm.runInNewContext(code, { exports, require: name => modules[name], navigator: { platform, clipboard }, URL, AbortController, AbortSignal,
    window: { setTimeout(fn) { timer = fn; return fn; }, clearTimeout(fn) { if (timer === fn) timer = undefined; } } });
  const nodes = node => node?.type === ErrorNotice ? nodes(ErrorNotice(node.props)) : node?.props ? [node, ...[node.props.children].flat(Infinity).flatMap(nodes)] : [];
  const render = () => { cursor = 0; return nodes(exports.BrowserDraft({ ventureId: "ven/a", ...venture })); };
  render();
  const find = key => render().find(node => node.type === key || node.props.children === key || node.props["aria-label"] === key)?.props;
  async function open() {
    find("Fill a form").onClick();
    render();
    await new Promise(setImmediate);
  }
  return { calls, find, open, render, tick: async () => { await timer?.(); }, offline() { available = false; } };
}

test("desktop ventures offer the draft and failed reads cannot start another window", async () => {
  const office = readFileSync(join(__dirname, "CompanyOffice.tsx"), "utf8");
  assert.match(office, /local && ventureId && <BrowserDraft ventureId=\{ventureId\}/);
  assert.ok(setup("Win32").find("Fill a form"));
  assert.equal(setup("iPhone").find("Fill a form"), undefined);
  const view = setup();
  assert.equal(view.calls.length, 0);
  view.offline();
  await view.open();
  view.find("textarea").onChange({ target: { value: "Garden tools" } });
  assert.equal(view.find("Start practice application").disabled, true);
  assert.ok(view.find("Check again"));
  assert.equal(view.find("Open a real venture with your own model to draft a form.").source, "browser.draft");
});

test("practice and public drafts validate facts, prevent repeat starts and survive dialog close", async () => {
  for (const url of ["", "https://example.org/application"]) {
    const { open, find, calls } = setup();
    await open();
    find("textarea").onChange({ target: { value: " short " } });
    assert.ok(find("Start practice application").disabled);
    find("textarea").onChange({ target: { value: " Garden tools " } });
    for (const bad of ["http://example.org", "https://name@example.org", "https://127.0.0.1", "https://example.org/?x=1", "https://example.org/#part"]) {
      find("input").onChange({ target: { value: bad } });
      assert.ok(find("Fill private copy").disabled);
      assert.equal(find("Use a public HTTPS link without login details, a query (?) or a fragment (#). Clear it to practice.").source, "browser.url");
    }
    find("input").onChange({ target: { value: url } });
    assert.equal(find(url ? "Fill private copy" : "Start practice application").disabled, false);
    const form = find("form");
    for (let i = 0; i < 2; i++) form.onSubmit({ preventDefault() {} });
    await new Promise(setImmediate);
    assert.deepEqual(calls.filter(c => c[1] === "POST"), [
      ["/api/ventures/ven%2Fa/browser-draft", "POST", { facts: "Garden tools", url }],
    ]);
    find("dialog").onClose();
    await open();
    assert.equal(find("form"), undefined);
    assert.equal(find("dd").children, "Garden tools");
    find("Stop and close window").onClick();
    await new Promise(setImmediate);
    assert.deepEqual(calls.at(-1), ["/api/ventures/ven%2Fa/browser-draft/draft%2F1/stop", "POST", undefined]);
    assert.ok(find("form"));
    assert.equal(find("dd").children, "Garden tools");
  }
});

test("only the venture name and current idea prefill, and edits win over later updates", async () => {
  const venture = { email: "private@example.org", raw_idea: "Old direction" };
  const { open, find, calls } = setup("MacIntel", venture);
  await open();
  assert.equal(find("textarea").value, "");
  Object.assign(venture, { name: "Loafwise", currentIdea: "Plan bakery production." });
  assert.equal(find("textarea").value, "Company: Loafwise\nIdea: Plan bakery production.");
  assert.equal(calls.length, 1);
  assert.equal(calls[0][1], "GET");
  find("textarea").onChange({ target: { value: "" } });
  venture.currentIdea = "Revised description";
  assert.equal(find("textarea").value, "");
  find("textarea").onChange({ target: { value: "Approved public description" } });
  find("form").onSubmit({ preventDefault() {} });
  await new Promise(setImmediate);
  assert.deepEqual(calls[1][2], { facts: "Approved public description", url: "" });
});

test("credential-like text is omitted from prefilled facts", async () => {
  const view = setup("MacIntel", { name: "Loafwise", currentIdea: "API_KEY=example" });
  await view.open();
  assert.equal(view.find("textarea").value, "Company: Loafwise");
});

test("copy writes only the answer, shows success or a fallback, and keeps evidence optional", async () => {
  const copied = [];
  const clipboard = { writeText: async value => copied.push(value) };
  const { open, find, render } = setup("MacIntel", { currentIdea: "Garden tools for growers" }, clipboard);
  await open();
  find("form").onSubmit({ preventDefault() {} });
  await new Promise(setImmediate);
  assert.equal(render().filter(node => node.type === "summary" && node.props.children === "Source").length, 1);
  assert.equal(find("details").children[1], "Garden tools for growers");
  assert.ok(find("Skipped"));
  assert.equal(find("Filled"), undefined);
  find("Copy answer for Name").onClick();
  await new Promise(setImmediate);
  assert.deepEqual(copied, ["Garden tools"]);
  assert.ok(find("Copied"));
  clipboard.writeText = async () => { throw new Error("Clipboard blocked"); };
  find("Copy answer for Market").onClick();
  await new Promise(setImmediate);
  assert.equal(find("Copied"), undefined);
  assert.equal(find("Select the answer and use the copy shortcut.").source, "browser.copy");
  assert.deepEqual(copied, ["Garden tools"]);
});

test("dismiss on backdrop click, leave dialog padding and answer clicks alone", async () => {
  const { open, find } = setup();
  await open();
  const dialog = find("dialog");
  let closed = 0;
  const currentTarget = { close: () => closed++, getBoundingClientRect: () => ({ left: 100, top: 100, right: 300, bottom: 300 }) };
  const click = (clientX, target = currentTarget) => {
    const event = { target, currentTarget, clientX, clientY: 210 };
    dialog.onPointerDown?.(event);
    dialog.onClick(event);
  };
  click(110);
  click(50, {});
  assert.equal(closed, 0);
  click(50);
  assert.equal(closed, 1);
});

test("paste questions from a private application without sending a link", async () => {
  const view = setup("Win32", { name: "RoomTempo" });
  await view.open();
  view.find("Paste questions").onClick();
  view.find("Application questions").onChange({ target: { value: "What do you make?\n\nWho uses it? " } });
  assert.equal(view.find("Draft answers").disabled, false);
  view.find("form").onSubmit({ preventDefault() {} });
  await new Promise(setImmediate);
  assert.deepEqual(view.calls.at(-1)[2], { facts: "Company: RoomTempo", questions: ["What do you make?", "Who uses it?"] });
});

const site = "https://apply.example.org";
const address = site + "/founders";
const facts = "Ledgerly reconciles invoices for finance teams.";
const questionLabels = ["What do you make?", "What is revenue?", "Who uses it?"];
const answers = [
  {label: questionLabels[0], value: "Invoice reconciliation", evidence: "reconciles invoices"},
  {label: questionLabels[2], value: "Finance teams", evidence: "finance teams"},
];
const status = (state, extra = {}) => ({id: "live/1", site, state, message: "", answers: [], skipped: [], ...extra});
const waiting = status("waiting");
const questions = status("questions", {review_id: "labels-1", questions: questionLabels, facts});
const review = status("review", {review_id: "answers-2", answers});
const ok = data => ({ok: true, status: 200, data});
const flush = () => new Promise(setImmediate);
const root = "/api/ventures/ven%2Fa/browser-draft";
const run = root + "/live%2F1";
const mark = (view, label, checked) => view.find(label).onChange({target: {checked}});
const click = async (view, label) => {
  const button = view.find(label);
  assert.ok(button && !button.disabled, label);
  button.onClick();
  await flush();
};
const approval = n => `I approve filling ${n} answer${n === 1 ? "" : "s"} on ${site}`;

test("the original form is opt-in per public link, and a pasted form cannot inherit it", async () => {
  const view = setup("MacIntel", {name: facts});
  await view.open();
  const link = value => view.find("input").onChange({target: {value}});
  for (const value of ["", "http://example.org", "https://127.0.0.1/", "https://u@example.org", site + ":9443/app", site + "?code=test"]) {
    link(value);
    assert.equal(view.find("Use the original form"), undefined, value);
  }
  link(address);
  assert.equal(view.find("Use the original form").checked, false);
  mark(view, "Use the original form", true);
  assert.ok(view.find("Open guided form"));
  link(address + "/next");
  assert.equal(view.find("Use the original form").checked, false);
  mark(view, "Use the original form", true);
  view.find("textarea").onChange({target: {value: "API_KEY=test-only"}});
  assert.ok(view.find("Open guided form").disabled);
  view.find("textarea").onChange({target: {value: facts}});
  await click(view, "Paste questions");
  view.find("Application questions").onChange({target: {value: questionLabels[0]}});
  view.find("form").onSubmit({preventDefault() {}});
  await flush();
  assert.deepEqual(view.calls.at(-1), [root, "POST", {facts, questions: [questionLabels[0]]}]);
});

test("a guided form waits for inspection, drafts chosen labels and fills only approved answers on the named site", async () => {
  let current = null;
  const view = setup("MacIntel", {currentIdea: facts}, undefined, (path, init) => {
    if (init.method === "POST") current = ({
      [root]: waiting, [run + "/inspect"]: questions, [run + "/draft"]: review,
      [run + "/fill"]: status("ready", {answers: answers.slice(1)}),
    })[path];
    return ok(current);
  });
  await view.open();
  view.find("textarea").onChange({target: {value: facts}});
  view.find("input").onChange({target: {value: address}});
  mark(view, "Use the original form", true);
  view.find("form").onSubmit({preventDefault() {}});
  await flush();
  view.render(); await flush(); await view.tick();
  const writes = () => view.calls.filter(call => call[1] === "POST");
  assert.deepEqual(writes(), [[root, "POST", {facts, url: address, on_site: true}]]);
  assert.ok(view.find(site));
  await click(view, "Inspect questions");
  assert.deepEqual(writes().at(-1), [run + "/inspect", "POST", undefined]);
  assert.ok(view.find(facts));
  mark(view, questionLabels[1], false);
  await view.tick();
  const draft = view.find("Draft 2 answers");
  draft.onClick(); draft.onClick();
  await flush();
  assert.equal(writes().length, 3);
  assert.deepEqual(writes().at(-1), [run + "/draft", "POST", {review_id: "labels-1", selected: [0, 2]}]);
  assert.ok(view.find(answers[0].value));
  assert.ok(view.find(answers[1].evidence));
  assert.equal(view.find(facts), undefined);
  assert.ok(view.find("Fill 2 answers").disabled);
  mark(view, approval(2), true);
  mark(view, answers[0].label, false);
  assert.equal(view.find(approval(1)).checked, false);
  assert.ok(view.find("Fill 1 answer").disabled);
  mark(view, approval(1), true);
  const fill = view.find("Fill 1 answer");
  assert.equal(fill.disabled, false);
  fill.onClick(); fill.onClick();
  await flush();
  assert.equal(writes().length, 4);
  assert.deepEqual(writes().at(-1), [run + "/fill", "POST", {review_id: "answers-2", selected: [1]}]);
  assert.ok(view.find("Verified on the site"));
  assert.ok(view.find(answers[1].value));
  assert.equal(view.find(answers[0].value), undefined);
  await click(view, "Inspect next page");
  assert.deepEqual(writes().at(-1), [run + "/inspect", "POST", undefined]);
});

test("TextEdit saves one checked snapshot on Mac without sending the content back", async () => {
  const notes = {review_id:"checked-2", count:2, missing:1, message:""};
  const file = "Opened and checked Venture-12.txt in TextEdit.";
  const label = "Save checked answers in TextEdit";
  let current = status("ready", {answers, notes});
  const view = setup("MacIntel", {}, undefined, (path, init) => {
    if (init.method === "POST") current = {...current, notes:{...notes, message:file}};
    return ok(current);
  });
  await view.open();
  assert.ok(view.find("2 checked answers across this form · 1 unanswered"));
  const save = view.find(label);
  assert.equal(save.disabled, false);
  save.onClick(); save.onClick(); await flush();
  assert.deepEqual(view.calls.filter(call => call[1] === "POST"), [[run + "/save", "POST", {review_id:"checked-2"}]]);
  assert.ok(view.find(file));
  assert.ok(view.find("Inspect next page"));
  assert.equal(view.find(label), undefined);
  for (const [platform, draft] of [["Win32", current], ["MacIntel", status("review", {notes, answers})],
    ["MacIntel", status("ready", {answers})], ["MacIntel", status("ready", {site:"", notes, answers})]]) {
    const unsupported = setup(platform, {}, undefined, () => ok({...draft, notes: draft.notes && notes}));
    await unsupported.open();
    assert.equal(unsupported.find(label), undefined);
  }
});

test("a stale application note reloads the checked count without creating another copy", async () => {
  const label = "Save checked answers in TextEdit";
  let current = status("waiting", {notes:{review_id:"old", count:1, missing:0}});
  const view = setup("MacIntel", {}, undefined, (_path, init) => {
    if (init.method === "POST") {
      current = status("ready", {notes:{review_id:"new", count:2, missing:0}});
      return {ok:false, status:409};
    }
    return ok(current);
  });
  await view.open();
  await click(view, label);
  assert.ok(view.find("2 checked answers across this form"));
  assert.equal(view.calls.filter(call => call[1] === "POST").length, 1);
});

test("a stale review reloads without replaying the fill and closing never retains approval", async () => {
  let current = review;
  const view = setup("Win32", {}, undefined, (_path, init) => {
    if (init.method !== "POST") return ok(current);
    current = {...review, review_id: "fresh"};
    return {ok: false, status: 409, data: {detail: "Review changed"}};
  });
  await view.open();
  mark(view, approval(2), true);
  view.find("dialog").onClose(); view.render();
  await view.open();
  assert.ok(view.find("Fill 2 answers").disabled);
  mark(view, approval(2), true);
  await click(view, "Fill 2 answers");
  view.render(); await flush();
  assert.equal(view.calls.at(-1)[1], "GET");
  assert.ok(view.find("Fill 2 answers").disabled);
  assert.equal(view.calls.filter(call => call[1] === "POST").length, 1);
  mark(view, approval(2), true);
  const outdated = view.find("Fill 2 answers");
  current = {...review, review_id: "newer"};
  await view.tick();
  assert.equal(view.find(approval(2)).checked, false);
  assert.ok(view.find("Fill 2 answers").disabled);
  outdated.onClick();
  await flush();
  assert.equal(view.calls.filter(call => call[1] === "POST").length, 1);
});

test("a paused venture explains how to resume and needs fresh consent to fill", async () => {
  const reason = "This venture is paused. Resume it before working on a form.";
  let paused = true, current = review;
  const view = setup("MacIntel", {}, undefined, (_path, init) => {
    if (init.method === "POST") {
      if (paused) return {ok: false, status: 409, data: {detail: reason}};
      current = status("ready", {answers});
    }
    return ok(current);
  });
  await view.open();
  mark(view, approval(2), true);
  await click(view, "Fill 2 answers");
  assert.ok(view.find(reason));
  assert.ok(view.find("Fill 2 answers").disabled);
  paused = false;
  await view.tick();
  assert.equal(view.calls.filter(call => call[1] === "POST").length, 1);
  mark(view, approval(2), true);
  await click(view, "Fill 2 answers");
  assert.ok(view.find("Verified on the site"));
  assert.equal(view.find(reason), undefined);
});

test("a rejected fill reloads independently of the old status poll", async () => {
  let resolve;
  const poll = new Promise(done => { resolve = done; });
  let phase = "initial";
  const view = setup("MacIntel", {}, undefined, (_path, init) => {
    if (init.method === "POST") {
      phase = "conflict";
      return {ok: false, status: 409};
    }
    if (phase === "initial") return ok(review);
    if (phase === "poll" || init.cache !== "no-store") return poll;
    return ok(waiting);
  });
  await view.open();
  mark(view, approval(2), true); await flush();
  phase = "poll";
  const pending = view.tick();
  await click(view, "Fill 2 answers");
  assert.ok(view.find("Inspect questions"));
  resolve(ok(review)); await pending; await flush();
  assert.equal(view.find(approval(2)), undefined);
  assert.equal(view.calls.filter(call => call[1] === "POST").length, 1);
});

test("a late poll cannot replace fresh labels and no selection sends nothing", async () => {
  let finish;
  const pending = new Promise(resolve => { finish = resolve; });
  let slow = false;
  const view = setup("MacIntel", {}, undefined, (_path, init) => {
    if (init.method === "POST") return ok(questions);
    return slow ? pending : ok(waiting);
  });
  await view.open();
  view.render(); await flush();
  slow = true;
  const oldPoll = view.tick();
  await click(view, "Inspect questions");
  finish(ok(waiting));
  await oldPoll;
  for (const label of questionLabels) mark(view, label, false);
  const draft = view.find("Draft 0 answers");
  assert.ok(draft.disabled);
  draft.onClick(); await flush();
  assert.deepEqual(view.calls.filter(call => call[1] === "POST"), [[run + "/inspect", "POST", undefined]]);
});

test("no answer can be approved or filled after the last answer is deselected", async () => {
  const view = setup("MacIntel", {}, undefined, () => ok(review));
  await view.open();
  mark(view, approval(2), true);
  for (const answer of answers) mark(view, answer.label, false);
  assert.equal(view.find(approval(0)).checked, false);
  assert.ok(view.find(approval(0)).disabled);
  const fill = view.find("Fill 0 answers");
  assert.ok(fill.disabled);
  fill.onClick(); await flush();
  assert.ok(view.calls.every(call => call[1] === "GET"));
});

test("Stop interrupts a long draft and a late model result cannot reopen its approval", async () => {
  let finish;
  const pending = new Promise(resolve => { finish = resolve; });
  let current = questions;
  const view = setup("MacIntel", {}, undefined, (path, init) => {
    if (init.method === "POST" && path.endsWith("/draft")) return pending;
    if (init.method === "POST" && path.endsWith("/stop")) current = status("closed");
    return ok(current);
  });
  await view.open();
  await click(view, "Draft 3 answers");
  assert.ok(view.find("Drafting answers…"));
  const stop = view.find("Stop and close window");
  assert.equal(stop.disabled, false);
  stop.onClick(); stop.onClick();
  await flush();
  finish(ok(review)); await flush();
  assert.equal(view.find(approval(2)), undefined);
  assert.ok(view.find("form"));
  assert.equal(view.calls.filter(call => call[0].endsWith("/stop")).length, 1);
});
