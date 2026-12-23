const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");
const guide = require("../../lib/capabilityGuide.ts");

const source = readFileSync(join(__dirname, "CapabilityGuide.tsx"), "utf8");
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
} }).outputText;
const nodes = value => Array.isArray(value) ? value.flatMap(nodes)
  : value?.props ? [value, ...nodes(value.props.children)] : [];
const text = value => Array.isArray(value) ? value.map(text).join(" ")
  : value?.props ? text(value.props.children) : typeof value === "string" ? value : "";

function render(ventureId, window = {}, capabilities = [], prefills = [], lifecycle) {
  const exports = {};
  const jsx = (type, props) => typeof type === "function" ? type(props) : { type, props };
  vm.runInNewContext(code, { exports, window, require(id) {
    if (id === "react") return { useRef: () => ({ current: null }), useEffect: callback => lifecycle?.effects.push(callback),
      useState: initial => {
        if (initial?.state === 'loading') return [lifecycle ? lifecycle.read || initial : {state: 'ready', items: capabilities},
          value => { if (lifecycle) lifecycle.read = value; }];
        if (initial === 'experiments' && lifecycle) return [lifecycle.choice || initial, choice => { lifecycle.choice = choice; }];
        if (initial === 0) return [lifecycle?.attempt || 0, update => { if (lifecycle) lifecycle.attempt = update(lifecycle.attempt || 0); }];
        return [initial, () => {}];
      } };
    if (id === "react/jsx-runtime") return { jsx, jsxs: jsx };
    if (id === "next/link" || id === "@/components/chat/ChatLink") return { default: "a", ChatAnchor: "a" };
    if (id === "@/lib/capabilityGuide") return guide;
    if (id === "@/lib/chatPrefill") return { prefillChat: (prompt, privateChat) => prefills.push(privateChat ? {privatePrompt: prompt} : prompt) };
    if (id === "@/components/layout/LocalModeBoundary") return { useFeatureVisibility: () => () => true };
    if (id === "@/lib/client") return { api: lifecycle?.api || (() => { throw Error('Unexpected capability fetch'); }) };
    if (id.endsWith('/capabilities/capabilities')) return require('../../app/settings/local/capabilities/capabilities.ts');
    if (id === "@/components/layout/AppShell") return { AppShell: "shell" };
    if (id === "@/components/layout/NavIcons") return { NAV_ICONS: new Proxy({}, { get: () => () => jsx("svg", {}) }) };
    if (id.endsWith(".module.css")) return { default: new Proxy({}, { get: (_, key) => key }) };
    throw new Error(`Unexpected guide dependency: ${id}`);
  } });
  return nodes(exports.CapabilityGuide({ ventureId }));
}

const domains = [
  { ventureId: "ven_warehouse_dispatch", audience: "warehouse dispatch teams" },
  { ventureId: "ven_weekend_hiking", audience: "weekend hiking groups" },
].map(domain => ({ ...domain, tree: render(domain.ventureId) }));

const readyCapabilities = ['research', 'find_customers', 'send_email', 'read_replies', 'landing_pages',
  'publish_pages', 'page_measurement', 'background_work', 'run_for_me_experiments', 'routines', 'connected_apps', 'content']
  .map(name => ({name, title: name, state: 'ready', missing: [], next_step: ''}));

function localCard(tree, id) {
  const card = tree.find(node => node.type === 'article' && node.props['aria-labelledby'] === `guide-${id}`);
  assert.ok(card, id);
  return card;
}

test('your local guide walks from the idea to evidence, builds and recovery across domains', () => {
  for (const { ventureId } of domains) {
    const tree = render(ventureId, {}, readyCapabilities);
    for (const [id, copy, href] of [
      ['clarify', /continue with what you shared/i, '/new?guide_prompt=clarify'],
      ['research', /keyless.*Tavily.*Exa/i, `/v/${ventureId}/research`],
      ['drafts', /source disclosure.*opt-out.*send caps.*Send a test to yourself/i, `/gtm?venture=${ventureId}`],
      ['experiments', /design.*Record what actually happened/i, `/v/${ventureId}/experiments`],
      ['page', /private preview.*ZIP/i, `/v/${ventureId}/site`],
      ['app-build', /your own.*tool/i, `/v/${ventureId}/builds`],
      ['coding-tools', /Claude Code, Codex, Cursor or OpenCode/i, '/settings/local#coding-tools'],
      ['local-models', /Ollama.*LM Studio.*OpenAI-compatible/i, '/settings/local#providers-title'],
      ['export-support', /replaces.*does not merge/i, '/settings/local#your-data-title'],
      ['privacy', /no telemetry.*updates are off by default/i, '/settings/local'],
    ]) {
      const card = localCard(tree, id);
      assert.match(text(card), copy, id);
      assert.equal(nodes(card).find(node => node.props['data-usage-control'] === 'guide_open')?.props.href, href, id);
    }
    assert.doesNotMatch(text(tree), /connected Gmail|Automate all emails|Buy more|\u2014/i);
  }
});

test('your local guide explains every build through your own coding tool across domains', () => {
  for (const domain of domains) {
    const tree = render(domain.ventureId, {}, readyCapabilities);
    const page = text(localCard(tree, 'page'));
    const build = text(localCard(tree, 'app-build'));
    const tools = text(localCard(tree, 'coding-tools'));
    assert.match(build, /Open my project folder.*without credentials.*reports\/revenue.sql/);
    assert.match(build, /Charlie helps you choose what to build/);
    assert.match(build, /writes.*brief.*starts it.*which checks ran/);
    assert.match(build, /Try the files yourself/);
    assert.match(text(localCard(tree, 'competitors')), /private question.*saved website check/);
    assert.match(text(localCard(tree, 'application')), /checked answers in TextEdit/);
    assert.match(build, /your laptop/);
    for (const copy of [page, build]) {
      assert.match(copy, /Watch or stop.*Build activity/);
      assert.match(copy, /Open result folder/);
      assert.match(copy, /Nothing is published.*you ask/);
      assert.match(copy, /Settings > Keys and connections > Coding tools/);
    }
    assert.match(tools, /Check the connection, review the detected location and choose Allow Charlie/);
    assert.match(tools, /your own subscription login/);
    assert.match(tools, /connection is not ready.*How to sign in.*check again/);
    assert.match(tools, /Connecting a tool does not start a build/);
    assert.ok(nodes(localCard(tree, 'coding-tools')).some(node => node.props.href === '/settings/local#coding-tools'));
    assert.match(page, /Without a connected tool, Charlie offers the connection steps/);
    assert.doesNotMatch(text(tree), /Supymem (?:builds|generates|makes) (?:your|a) (?:code|pages|landing page)|\u2014/);
    assert.ok(!build.includes(domain.audience));
  }
});

test('your local spending guidance distinguishes your saved cap from provider quota across domains', () => {
  for (const domain of domains) {
    const tree = render(domain.ventureId, {}, readyCapabilities);
    assert.match(text(localCard(tree, 'account')), /Monthly spending limit.*Keys and connections/);
    assert.match(text(localCard(tree, 'account')), /provider.*account/i);
    assert.match(text(tree.filter(node => node.props['data-usage-control'] === 'guide_faq')), /Monthly spending limit/);
    assert.doesNotMatch(text(tree), /Buy more|team reviews|invitation code|beta download|supymem\.com|Coming soon|Broader access|eligible workspaces|preview access|contact support/i);
  }
});

test('your local account and privacy actions open your saved settings across domains', () => {
  for (const domain of domains) {
    const tree = render(domain.ventureId, {}, readyCapabilities);
    for (const id of ['account', 'privacy']) {
      assert.ok(nodes(localCard(tree, id)).some(node => node.type === 'a' && node.props.href === '/settings/local'), id);
    }
    assert.doesNotMatch(text(tree.filter(node => node.props['data-usage-control'] === 'guide_faq')), /beta|invitation|approve the Mac connection/i);
  }
});

test('every local example fills a chat draft without replacing its screen link or starting work', () => {
  const prompts = guide.GUIDE_CAPABILITIES.filter(card => card.prompt);
  for (const domain of domains) {
    const prefills = [];
    const tree = render(domain.ventureId, {}, readyCapabilities, prefills);
    assert.equal(prefills.length, 0, 'Rendering never starts work');
    assert.deepEqual(tree.filter(node => node.props['data-guide-prompt']).map(node => node.props['data-guide-prompt']), prompts.map(card => card.id));
    for (const { id, destination } of prompts) {
      const card = nodes(localCard(tree, id));
      card.find(node => node.props['data-guide-prompt'] === id).props.onClick();
      assert.equal(card.find(node => node.props['data-usage-control'] === 'guide_open').props.href,
        guide.guideDestinationHref(destination, domain.ventureId));
    }
    assert.deepEqual(prefills, prompts.map(card => ["pilot", "watch-pilot", "model-build", "routines", "application", "competitors"].includes(card.id) ? {privatePrompt: card.prompt} : card.prompt));
  }
});

test('your guide preserves the exact owner setup step instead of offering blocked research across domains', () => {
  for (const domain of domains) {
    for (const state of ['off', 'needs_setup']) {
      const next_step = 'Open Settings > Capabilities and turn on Research, then request your research again.';
      const capabilities = readyCapabilities.map(item => item.name === 'research' ? {...item, state, next_step} : item);
      const tree = render(domain.ventureId, {}, capabilities);
      const card = localCard(tree, 'research');
      assert.ok(text(card).includes(next_step));
      const action = nodes(card).find(node => node.props['data-usage-control'] === 'guide_open');
      assert.equal(action.type, 'a');
      assert.equal(action.props.href, '/settings/local/capabilities');
      assert.equal(action.props.onClick, undefined);
      assert.ok(!nodes(card).some(node => node.props['data-guide-prompt']));
    }
    const tree = render(domain.ventureId, {});
    assert.match(text(localCard(tree, 'research')), /Settings > Capabilities/);
  }
});

test('your local guide reads saved feature readiness before offering a research action across domains', async () => {
  for (const domain of domains) {
    const calls = [], prefills = [];
    const lifecycle = {effects: [], async api(path) {
      calls.push(path);
      return {ok: true, data: {capabilities: readyCapabilities}};
    }};
    const initial = render(domain.ventureId, {}, [], prefills, lifecycle);
    assert.equal(nodes(localCard(initial, 'research')).find(node => node.props['data-usage-control'] === 'guide_open').props.href, '/settings/local/capabilities');
    lifecycle.effects.splice(0).forEach(effect => effect());
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls, ['/api/local/capabilities']);
    const loaded = render(domain.ventureId, {}, [], prefills, lifecycle);
    assert.equal(nodes(localCard(loaded, 'research')).find(node => node.props['data-guide-prompt'] === 'research').type, 'button');
    assert.deepEqual(prefills, []);
  }
});

test('your local guide distinguishes a pending read from failed status and can retry in place', async () => {
  for (const {ventureId} of domains) {
    const calls = [];
    const lifecycle = {effects: [], async api(path) {
      calls.push(path);
      return {ok: true, data: calls.length === 1 ? {capabilities: [{}]} : {capabilities: readyCapabilities}};
    }};
    const draw = () => render(ventureId, {}, [], [], lifecycle);
    let tree = draw();
    assert.match(text(tree), /Loading your feature status/);
    lifecycle.effects.shift()();
    await new Promise(resolve => setImmediate(resolve));
    tree = draw();
    assert.match(text(tree), /Couldn’t load your feature status/);
    assert.match(text(localCard(tree, 'coding-tools')), /Coding tools/);
    const retry = tree.find(node => node.type === 'button' && node.props.children === 'Try again');
    assert.ok(retry);
    lifecycle.effects.length = 0;
    retry.props.onClick();
    assert.match(text(draw()), /Loading your feature status/);
    assert.equal(lifecycle.attempt, 1);
    lifecycle.effects.shift()();
    await new Promise(resolve => setImmediate(resolve));
    tree = draw();
    assert.deepEqual(calls, ['/api/local/capabilities', '/api/local/capabilities']);
    assert.equal(nodes(localCard(tree, 'research')).find(node => node.props['data-guide-prompt'] === 'research').type, 'button');
  }
});

test('your local publication guide uses your saved publishing destination across domains', () => {
  for (const domain of domains) {
    const tree = render(domain.ventureId, {}, readyCapabilities);
    assert.match(text(tree), /Vercel, Netlify or S3/);
    assert.match(text(tree), /Keys and connections.*publishing/i);
    assert.doesNotMatch(text(tree), /\.supymem\.com/);
    assert.equal(tree.some(node => node.props['data-usage-control'] === 'guide_upcoming'), false);
    assert.equal(tree.some(node => node.type === 'button' && text(node) === 'Coming next'), false);
  }
});

test("guide fills the window with stretching panels and a scrolling card canvas in either domain", () => {
  const css = readFileSync(join(__dirname, "CapabilityGuide.module.css"), "utf8");
  const office = readFileSync(join(__dirname, "../office/CompanyOffice.module.css"), "utf8");
  domains.forEach(domain => {
    assert.equal(domain.tree[0].props.className, "guide");
    const shell = css.match(/:global\(\.app-shell\.home-shell\):has\(\.guide\)\s*\{([^}]*)\}/)?.[1];
    assert.ok(shell, `The guide fills your window for ${domain.audience}`);
    assert.match(shell, /height:\s*100%/);
    assert.match(shell, /min-height:\s*0/);
    for (const name of ["home", "main"]) {
      const panel = office.match(new RegExp(`\\.${name}\\s*\\{([^}]*)\\}`))[1];
      assert.match(panel, /min-height:\s*0/);
      assert.doesNotMatch(panel, /(?:^|[;\s])(?:height|max-height):/);
    }
    const canvas = office.match(/\.canvas\s*\{([^}]*)\}/)[1];
    assert.match(canvas, /min-height:\s*0/);
    assert.match(canvas, /overflow:\s*auto/);
    const start = domain.tree.find(node => node.type === "section" && node.props.id === "guide-begin");
    const choices = nodes(start).filter(node => node.props["aria-pressed"] !== undefined);
    assert.equal(choices.length, 6);
    assert.equal(choices.filter(node => node.props["aria-pressed"]).length, 1);
  });
});

test("your guide jumps scroll only its own canvas and keep the shell non-scrollable in either domain", () => {
  const css = readFileSync(join(__dirname, "../../styles/tokens.css"), "utf8");
  domains.forEach(domain => {
    const tree = render(domain.ventureId, { getComputedStyle: () => ({ scrollMarginTop: "24px" }) });
    const links = tree.filter(node => node.type === "a" && node.props.href?.startsWith("#"));
    assert.ok(links.length > 0);
    for (const top of [60, 128]) {
      const container = { scrollTop: 175, clientTop: 2, getBoundingClientRect: () => ({ top }) };
      let focused = 0;
      const sections = new Map(tree.filter(node => node.type === "section").map((node, index) => [
        `#${node.props.id}`, { getBoundingClientRect: () => ({ top: top + container.clientTop + 500 + index * 200 - container.scrollTop }),
          focus(options) { assert.equal(node.props.tabIndex, -1); assert.equal(options.preventScroll, true); focused++; } },
      ]));
      tree[0].props.ref.current = {
        closest(selector) { assert.equal(selector, ".workspace-body"); return container; },
        querySelector(selector) { assert.ok(sections.has(selector)); return sections.get(selector); },
      };
      for (const link of links) {
        assert.equal(typeof link.props.onClick, "function", `${link.props.href} must prevent native ancestor scrolling for ${domain.audience}`);
        for (const initialScroll of [0, 175]) {
          container.scrollTop = initialScroll;
          const targetTop = sections.get(link.props.href).getBoundingClientRect().top;
          const event = { currentTarget: { hash: link.props.href }, defaultPrevented: false,
            preventDefault() { this.defaultPrevented = true; } };
          link.props.onClick(event);
          assert.equal(event.defaultPrevented, true);
          assert.equal(container.scrollTop, initialScroll + targetTop - top - container.clientTop - 24);
        }
      }
      assert.equal(focused, links.length * 2);
      tree[0].props.ref.current = null;
      const event = { currentTarget: { hash: links[0].props.href }, defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; } };
      links[0].props.onClick(event);
      assert.equal(event.defaultPrevented, true);
    }
    assert.doesNotMatch(source, /scrollIntoView|document\.|window\.scroll|location\.hash/);
    const root = css.match(/html:has\(\.app-shell\), body:has\(\.app-shell\)\s*\{([^}]*)\}/)?.[1];
    assert.ok(root, `All shell pages lock your document for ${domain.audience}`);
    assert.match(root, /height:\s*100%/);
    assert.match(root, /overflow:\s*clip/);
    for (const selector of [".app-shell", ".app-shell.home-shell"]) {
      const shell = css.match(new RegExp(`(?:^|\\n)${selector.replaceAll(".", "\\.")}\\s*\\{([^}]*)\\}`))?.[1];
      assert.ok(shell);
      assert.match(shell, /overflow:\s*clip/);
    }
  });
});

test('desktop guide teaches a decision with offline artwork and only fills a draft on request', () => {
  const drafts = [];
  const tree = render('ven_trial', {}, readyCapabilities, drafts);
  assert.ok(!tree.some(n => n.type === 'img' && n.props.src.startsWith('/guide/')));
  for (const label of ['I have an idea', 'I need customers', 'I have results', 'I’m stepping away']) {
    assert.ok(tree.some(n => n.type === 'button' && text(n) === label), label);
  }
  assert.ok(tree.some(n => n.type === 'svg' && n.props.role === 'img'));
  assert.deepEqual(drafts, []);
  tree.find(n => n.props['data-usage-control'] === 'guide_example').props.onClick();
  assert.deepEqual(drafts, ['Design an experiment to test whether my audience has this problem.']);
  for (const id of ['model-build','application','documents','pilot','routines']) localCard(tree,id);
});

test('all six illustrated examples switch drafts and respect feature setup', () => {
  const lifecycle = {effects: [], read: {state: 'ready', items: readyCapabilities}};
  const drafts = [];
  const view = () => render('ven_trial', {}, [], drafts, lifecycle);
  const drawings = new Set();
  for (const [label, expected] of [
    ['I have an idea', 'Design an experiment to test whether my audience has this problem.'],
    ['I need an app', {privatePrompt:'Use my model to build an app that calculates monthly cost from seats and price per seat. Save every quote.'}],
    ['I need customers', 'Find customers who fit my venture.'],
    ['I’m testing with users', {privatePrompt:'Watch my pilot for a week. At least four of five people must finish setup unaided. Nobody should use the wrong endpoint.'}],
    ['I have results', {privatePrompt: 'Run a founder review now.'}],
    ['I’m stepping away', {privatePrompt: 'Every morning run a founder review.'}],
  ]) {
    view().find(n => n.type === 'button' && text(n) === label).props.onClick();
    const next = view();
    const drawing = next.find(node => node.type === "svg" && node.props.role === "img");
    assert.ok(drawing?.props["aria-label"] && nodes(drawing).some(node => node.type === "path"));
    drawings.add(drawing.props["aria-label"]);
    assert.equal(text(next.find(n => n.props['aria-pressed'] === true)), label);
    assert.deepEqual(drafts, []);
    next.find(n => n.props['data-usage-control'] === 'guide_example').props.onClick();
    assert.deepEqual(drafts.pop(), expected);
  }
  assert.equal(drawings.size, 6);
  for (const [label, id] of [['I have results', 'pilot'], ['I’m stepping away', 'routines']]) {
    view().find(n => n.type === 'button' && text(n) === label).props.onClick();
    for (const missing of ['routines', 'background_work', 'content']) {
      const next_step = 'Set up ' + missing;
      lifecycle.read.items = readyCapabilities.map(c => c.name === missing ? {...c, state: 'off', next_step} : c);
      const blocked = view();
      assert.ok(!blocked.some(n => n.props['data-usage-control'] === 'guide_example'), missing);
      assert.ok(blocked.some(n => n.props.href === '/settings/local/capabilities' && text(n) === 'Check feature setup'));
      const card = localCard(blocked, id);
      assert.ok(text(card).includes(next_step));
      assert.ok(!nodes(card).some(node => node.props['data-guide-prompt']));
    }
  }
});

test("the app example opens an editable starter without a venture and names one exact expected result", () => {
  const lifecycle = {effects: [], read: {state:"ready", items:readyCapabilities}};
  const drafts = [];
  const view = () => render(undefined, {}, [], drafts, lifecycle);
  view().find(node => node.type === "button" && text(node) === "I need an app").props.onClick();
  const example = view();
  assert.equal(example.find(node=>node.props.className==='primary')?.props.href, '/new?guide_prompt=model-build');
  const card = localCard(example,'model-build');
  assert.equal(nodes(card).find(node=>node.props['data-usage-control']==='guide_open').props.href, '/new?guide_prompt=model-build');
  assert.match(text(card), /Expected: \$100/);
  assert.deepEqual(drafts, []);
  assert.equal(guide.guidePromptById('model-build'), guide.GUIDE_CAPABILITIES.find(card=>card.id==='model-build').prompt);
  assert.equal(guide.guidePromptById('model-build&send=1'), undefined);
});

test("desktop guide opens an editable first offer and separates checking from changing direction", () => {
  const start = nodes(localCard(render(undefined, {}, readyCapabilities), "clarify"))
    .find(node => node.props["data-usage-control"] === "guide_open");
  assert.equal(start.props.href, "/new?guide_prompt=clarify");
  assert.match(guide.guidePromptById("clarify"), /Pick one service.*customer and price/);

  const drafts = [];
  const tree = render("payroll", {}, readyCapabilities, drafts);
  for (const [query, id] of [["idea history", "record-results"], ["private first test", "competitors"], ["YC", "application"]]) {
    assert.ok(guide.filterGuideCapabilities(query, "All topics", "Any stage").some(card => card.id === id));
    const card = nodes(localCard(tree, id));
    card.find(node => node.props["data-guide-prompt"] === id).props.onClick();
  }
  const idea = localCard(tree, "record-results");
  assert.match(text(idea), /Why did we pivot.*Pivot our audience to small law firms/);
  assert.ok(nodes(idea).some(node => node.props.href === "/v/payroll/idea/current"));
  assert.match(text(localCard(tree, "competitors")), /20.*incomplete.*unknown/i);
  assert.match(text(localCard(tree, "application")), /practice.*Nothing is submitted/i);
  assert.deepEqual(drafts, ["Show our current market plan", {
    privatePrompt: "Run a private test. Check 10 public payroll software websites for a published price. Stop if fewer than 3 qualify.",
  }, {privatePrompt: "Draft YC application answers."}]);
});
