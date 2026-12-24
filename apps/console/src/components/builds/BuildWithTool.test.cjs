const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");
const { renderToStaticMarkup } = require("react-dom/server");
const source = readFileSync(__dirname + "/BuildWithTool.tsx", "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
} }).outputText;

async function picker(consent, overrides = {}) {
  const lib = await import("../../lib/codingAgents.ts");
  let epoch = 1, cursor, load;
  const slots = [], calls = [], builds = [], exports = {};
  const hooks = {
    useState(initial) {
      const i = cursor++;
      if (!(i in slots)) slots[i] = initial;
      return [slots[i], value => { slots[i] = typeof value === "function" ? value(slots[i]) : value; }];
    },
    useEffect(effect) { load = effect; },
  };
  const client = {
    ensureSession: async () => ({ ok: true }), verifiedSessionSubject: () => "owner", verifiedSessionEpoch: () => epoch,
    async api(path) {
      calls.push(path);
      if (path === "/api/ui-config") return { ok: true, data: { coding_agents: { consent } } };
      assert.equal(path, "/api/local-tools/coding-agents");
      return { ok: true, data: { tools: lib.CODING_AGENTS.map(({ name }) => ({
        name, cli_path: name, installed: true, connected: true, signed_in: true, coding_available: true, ...overrides[name],
      })) } };
    },
  };
  vm.runInNewContext(code, { exports, AbortSignal, require: id => id === "react" ? hooks
    : id === "@/lib/client" ? client : id === "@/lib/codingAgents" ? lib
    : id === "next/link" ? { default: "a" } : require(id) });
  const render = props => {
    cursor = 0;
    return exports.BuildWithTool({ refresh: 0, onBuild: provider => builds.push(provider), ...props });
  };
  const reload = async () => {
    render();
    load();
    await new Promise(resolve => setImmediate(resolve));
  };
  await reload();
  return { render, reload, calls, builds, retire: () => ++epoch };
}

test("a founder without a connected tool gets a setup link and no sign-in checks", async () => {
  const view = await picker({ codex: false });
  assert.deepEqual(view.calls, ["/api/ui-config"]);
  const html = renderToStaticMarkup(view.render());
  assert.match(html, /settings\/local#coding-tools/);
  assert.doesNotMatch(html, /button|select/);
});

test("only allowed and verified tools can receive a build, including after an account change", async () => {
  const view = await picker({ codex: true, claude: false, cursor: true, opencode: true }, { cursor: { candidate: "pending" } });
  const html = renderToStaticMarkup(view.render());
  assert.match(html, /Codex/);
  assert.match(html, /OpenCode/);
  assert.doesNotMatch(html, /Cursor|Claude/);
  const child = type => view.render().props.children.flat().find(node => node?.type === type);
  child("select").props.onChange({ target: { value: "opencode" } });
  assert.match(renderToStaticMarkup(view.render()), /Build with OpenCode/);
  const button = child("button");
  button.props.onClick();
  assert.deepEqual(view.builds, ["opencode"]);
  assert.match(renderToStaticMarkup(view.render({ disabled: true, locked: true })), /<button[^>]*disabled/);
  view.retire();
  button.props.onClick();
  assert.deepEqual(view.builds, ["opencode"]);
  assert.doesNotMatch(renderToStaticMarkup(view.render()), /Build with OpenCode/);
});

test("an unusable or unapproved tool is never offered, even with an old ready verdict", async () => {
  for (const override of [{ connected: false }, { signed_in: null }, { coding_available: false }, { unsafe_location: true },
    { installed: false }, { cli_path: null }, { build_blocked_message: "Install Git" }]) {
    const view = await picker({ claude: true }, { claude: override });
    const html = renderToStaticMarkup(view.render());
    assert.match(html, /settings\/local#coding-tools/);
    assert.doesNotMatch(html, /Build with/);
  }
});

test("a retry sticks to the original default tool even if a different tool becomes available", async () => {
  const consent = { codex: true };
  const view = await picker(consent);
  view.render().props.children.find(node => node?.type === "button").props.onClick();
  consent.claude = true;
  await view.reload();
  const retry = { locked: true, retry: true };
  const markup = () => renderToStaticMarkup(view.render(retry));
  assert.match(markup(), /selected="">Codex/);
  consent.codex = false;
  await view.reload();
  assert.match(markup(), /Reconnect Codex/);
  assert.doesNotMatch(markup(), /button|Claude/);
});
