const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const code = ts.transpileModule(readFileSync(join(__dirname, "BrowserDraft.tsx"), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
}).outputText;

function setup(platform = "MacIntel", venture = {}, clipboard) {
  const hooks = [], calls = [], exports = {};
  let cursor, current = null, available = true;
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
    if (init.method === "POST") current = {
      id: "draft/1", state: path.endsWith("/stop") ? "closed" : "ready",
      message: "Review answers", answers: [{ label: "Name", value: "Garden tools", evidence: "Garden tools for growers" }, { label: "Market", value: "Growers" }], filled: ["Name", "Market"], skipped: ["Email"],
    };
    return available ? { ok: true, data: current } : { ok: false, data: { detail: "Open a real venture with your own model to draft a form." } };
  };
  const ErrorNotice = ({ error, source }) => ({ type: "p", props: { role: "alert", source, children: error } });
  const modules = { "@/components/primitives/ErrorNotice": { ErrorNotice }, react, "react/jsx-runtime": require("react/jsx-runtime"), "@/lib/client": { api }, "./BrowserDraft.module.css": { default: {} } };
  vm.runInNewContext(code, { exports, require: name => modules[name], navigator: { platform, clipboard }, URL, AbortController,
    window: { setTimeout() {}, clearTimeout() {} } });
  const nodes = node => node?.type === ErrorNotice ? nodes(ErrorNotice(node.props)) : node?.props ? [node, ...[node.props.children].flat(Infinity).flatMap(nodes)] : [];
  const render = () => { cursor = 0; return nodes(exports.BrowserDraft({ ventureId: "ven/a", ...venture })); };
  render();
  const find = key => render().find(node => node.type === key || node.props.children === key || node.props["aria-label"] === key)?.props;
  async function open() {
    find("Fill a form").onClick();
    render();
    await new Promise(setImmediate);
  }
  return { calls, find, open, render, offline() { available = false; } };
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
