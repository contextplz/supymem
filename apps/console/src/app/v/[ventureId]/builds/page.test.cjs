const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');
const ts = require('typescript');
const {savedBuildActivity} = require('../../../../lib/chatRouteAction.ts');

test('checking an uncertain build only unlocks a safe retry or the exact saved receipt', async () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  const methods = [];
  function find(node) {if (ts.isFunctionDeclaration(node) && ['buildReceiptMatches', 'reconcileBuild'].includes(node.name?.text)) methods.push(node.getText(source)); ts.forEachChild(node, find);}
  find(source);
  assert.equal(methods.length, 2);
  for (const ventureId of ['ven_fleet', 'ven_baking']) {
    const saved = {id: 'dwo_attempt', venture_id: ventureId};
    for (const [result, outcome] of [[{ok: true, data: {...saved, venture_id: 'other'}}, null],
      [{ok: true, data: {...saved, id: 'dwo_unrelated'}}, null], [{ok: false, status: 404}, 'retry'],
      [{ok: false, status: 500}, null], [{ok: true, data: saved}, 'saved']]) {
      const attempt = {id: saved.id, epoch: 1, subject: 'owner'};
      const context = {ventureId, attempt: {current: attempt}, dispatch: {current: false},
        currentOwner: () => true, setRetryReady: value => {if (value) context.outcome = 'retry';},
        setRecovered: () => {context.outcome = 'saved';}, setHeld() {}, setInstruction() {}, setError() {},
        api: async path => {assert.equal(path, `/api/ventures/${ventureId}/device-work-orders/${saved.id}`); return result;}};
      vm.runInNewContext(ts.transpileModule(methods.join('\n') + ';globalThis.run = reconcileBuild;', {compilerOptions: {target: ts.ScriptTarget.ES2022}}).outputText, context);
      await context.run(() => true);
      assert.equal(context.outcome || null, outcome);
      assert.equal(context.attempt.current, outcome === 'saved' ? null : attempt);
    }
  }
});

test('your local build request starts one scoped coding order, not an internal build', async () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  let method;
  let matches;
  function find(node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === 'requestBuild') method = node.getText(source);
    if (ts.isFunctionDeclaration(node) && node.name?.text === 'buildReceiptMatches') matches = node.getText(source);
    ts.forEachChild(node, find);
  }
  find(source); assert.ok(method, 'Your local build screen needs a working build action');
  const key = 'dwo_12345678123442348234123456789012';
  for (const domain of ['Fleet purchasing', 'Home baking']) for (const provider of ['codex', 'claude', 'cursor', 'opencode']) for (const result of [
    {ok: true, data: {id: key, venture_id: domain}},
    {ok: false, status: 409, data: {detail: {code: 'build_tool_needs_setup'}}},
    {ok: false, status: 409, data: {detail: {code: 'device_project_source_required', message: 'Check your result folder.'}}},
    {ok: true, data: {id: 'order-a', venture_id: 'another-venture'}},
  ]) {
    const calls = [], routes = [], errors = [];
    const context = {ventureId: domain, instruction: `Build my app for ${domain}.`, dispatch: {current: false}, attempt: {current: null},
      retryReady: false, currentOwner: () => true, crypto: {randomUUID: () => '12345678-1234-4234-8234-123456789012'},
      owner: {current: domain}, ensureSession: async () => {}, verifiedSessionEpoch: () => 1,
      verifiedSessionSubject: () => 'owner', apiErrorCode: value => value.data?.detail?.code,
      apiFailure: () => 'Open Builds and refresh your saved work.', safeLoopText: value => value,
      setBusy() {}, setHeld() {}, setRetryReady() {}, setRecovered() {}, setError: value => errors.push(value), setInstruction() {},
      routeInChat: path => {routes.push(path); return true;}, window: {location: {assign: assert.fail}},
      api: async (path, init) => {calls.push({path, body: JSON.parse(init.body)}); return result;}};
    vm.runInNewContext(ts.transpileModule(`${matches}\n${method};globalThis.run = requestBuild;`, {compilerOptions: {target: ts.ScriptTarget.ES2022}}).outputText, context);
    await Promise.all([context.run(provider), context.run(provider)]);
    assert.equal(calls.length, 1); assert.equal(calls[0].path, '/api/coding/dispatch');
    assert.equal(calls[0].body.prompt, context.instruction);
    assert.deepEqual(calls[0].body.prefs, [provider]);
    assert.equal(calls[0].body.kind, 'product');
    assert.equal(calls[0].body.order_id, key);
    assert.equal(routes.length, result.ok && result.data.venture_id === domain ? 1 : 0);
    if (result.data.detail?.code === 'device_project_source_required') assert.equal(errors.at(-1), 'Check your result folder.');
    else if (!result.ok) assert.match(errors.at(-1), /Settings > Keys and connections > Coding tools/);
    if (result.ok && result.data.venture_id !== domain) {
      assert.equal(context.attempt.current.id, key);
      context.retryReady = true;
      await context.run(provider === 'cursor' ? 'codex' : 'cursor');
      assert.deepEqual(calls[1].body, calls[0].body);
    }
  }
});

test('your local build screen lists venture-scoped coding orders without hosted builder calls', async () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  let workspace, matches;
  function find(node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === 'LocalBuildWorkspace') workspace = node.getText(source);
    if (ts.isFunctionDeclaration(node) && node.name?.text === 'buildReceiptMatches') matches = node.getText(source);
    ts.forEachChild(node, find);
  }
  find(source);
  assert.ok(workspace, 'The local build screen must not use the hosted workspace');
  for (const domain of ['Factory procurement', 'Family gardening']) {
    let cursor = 0;
    const state = [], effects = [], calls = [], exports = {};
    const context = {exports, AbortSignal, briefs: new Map(), AppShell: 'AppShell', Link: 'Link', BuildWithTool: 'BuildWithTool', PilotPanel: 'PilotPanel', ErrorNotice: 'ErrorNotice',
      safeLoopText: value => value, codingToolLabel: value => value, ensureSession: async () => {},
      verifiedSessionSubject: () => 'owner', verifiedSessionEpoch: () => 1,
      useState(initial) {const index = cursor++; if (!(index in state)) state[index] = initial;
        return [state[index], value => {state[index] = typeof value === 'function' ? value(state[index]) : value;}];},
      useRef: initial => ({current: initial}),
      useEffect: effect => effects.push(effect), window: {setInterval: () => 1, clearInterval() {}, addEventListener() {}, removeEventListener() {}},
      api: async url => {calls.push(url); return {ok: true, data: {orders: [
        {id: 'owned-order', state: 'failed', title: domain},
        {id: 'other-order', venture_id: 'another-venture', state: 'claimed', manifest: {title: 'private-fixture', coding_loop_verification: {provider: 'codex'}}},
      ]}};}, require};
    vm.runInNewContext(ts.transpileModule(`${matches}\n${workspace};exports.render = LocalBuildWorkspace;`, {compilerOptions: {
      target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS,
    }}).outputText, context);
    exports.render({ventureId: domain});
    const cleanup = effects.at(-1)();
    await new Promise(resolve => setImmediate(resolve));
    cursor = 0;
    const tree = JSON.stringify(exports.render({ventureId: domain}));
    cleanup();
    assert.deepEqual(calls, [`/api/ventures/${encodeURIComponent(domain)}/device-work-orders`]);
    assert.match(tree, /owned-order|Watch build and open result|Connect your coding tool/);
    assert.match(tree, /Build failed/);
    assert.doesNotMatch(tree, /Ready to start/);
    assert.doesNotMatch(tree, /other-order|private-fixture|credit|estimate|budget/i);
  }
});

test('Builds opens the requested device order only in the matching desktop venture', () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  const route = source.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'BuildRoute');
  const code = ts.transpileModule(route.getText(source) + ';globalThis.render = BuildRoute;', {compilerOptions: {
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS,
  }}).outputText;
  for (const ventureId of ['ven_fleet', 'ven_garden']) {
    let local = false, run = 'dwo_older';
    const context = {exports: {}, require, LocalBuildWorkspace: 'workspace', savedBuildActivity,
      useParams: () => ({ventureId}), useSearchParams: () => new URLSearchParams({run}),
      isLocalConsole: () => local, redirect: href => {throw new Error(href);}};
    vm.runInNewContext(code, context);
    assert.match(JSON.stringify(context.render()), /desktop app/i);
    local = true;
    assert.throws(context.render, {message: '/v/' + ventureId + '/device-work-orders/dwo_older'});
    for (run of ['', 'dwo_../other', 'bsi_older']) {
      const workspace = context.render();
      assert.equal(workspace.type, 'workspace');
      assert.equal(workspace.props.ventureId, ventureId);
    }
  }
});

test('model builds send one direct request and preserve the prompt on failure', async () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  let method;
  function visit(node) { if (ts.isFunctionDeclaration(node) && node.name?.text === 'buildWithModel') method = node.getText(source); ts.forEachChild(node, visit); }
  visit(source);
  for (const ok of [true, false]) for (const revision of [null, {id: 'doc_first'}]) {
    const calls = [], context = {modelPath: '/api/ventures/ven_fleet/model-apps', instruction: ' Build a dispatch board ', revision,
      canRevise: true, setRevision(value) {context.revision = value;}, setSaveNote() {},
      dispatch: {current: false}, held: false, currentOwner: () => true, verifiedSessionEpoch: () => 1,
      verifiedSessionSubject: () => 'owner', setBusy() {}, setModelBusy() {}, setRefresh() {}, setError() {},
      setInstruction: value => {context.instruction = value;},
      api: async (path, init) => {calls.push([path, init.method, JSON.parse(init.body)]); return {ok};}};
    vm.runInNewContext(ts.transpileModule(method + ';globalThis.run = buildWithModel;', {compilerOptions: {target: ts.ScriptTarget.ES2022}}).outputText, context);
    await Promise.all([context.run(), context.run()]);
    assert.deepEqual(calls, [[context.modelPath, 'POST', {prompt: 'Build a dispatch board', ...(revision && {revise_id: revision.id})}]]);
    assert.equal(context.revision, ok ? null : revision);
    assert.equal(context.instruction.trim(), ok ? '' : 'Build a dispatch board');
  }
});

test('repeating an example sends one request for exactly that version and checks the receipt', async () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  let method;
  function visit(node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === 'replayExample') method = node.getText(source);
    ts.forEachChild(node, visit);
  }
  visit(source);
  assert.ok(method);
  for (const id of ['doc_old', 'doc_other']) {
    const calls = [];
    let refreshed = 0, error = '', busy;
    const context = {modelPath: '/api/ventures/v/model-apps', currentOwner: () => true,
      dispatch: {current: false}, verifiedSessionEpoch: () => 1, verifiedSessionSubject: () => 'owner',
      setBusy(b) {busy = b;}, setChecking() {}, setError(e) {error = e;}, setSaveNote() {}, setRefresh() {refreshed++;},
      api: async (path, init) => {calls.push([path, init.method]); return {ok: true, data: {id}};}};
    vm.runInNewContext(ts.transpileModule(method + ';globalThis.run=replayExample;', {compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText, context);
    await Promise.all([context.run('doc_old'), context.run('doc_old')]);
    assert.deepEqual(calls, [['/api/ventures/v/model-apps/doc_old/check','POST']]);
    assert.equal(refreshed, id === 'doc_old' ? 1 : 0);
    assert.equal(Boolean(error), id !== 'doc_old');
    assert.equal(busy, false);
  }
});

test('downloads carry the project title and report success only for a completed save', async () => {
  const source = ts.createSourceFile('page.tsx', readFileSync(__dirname + '/page.tsx', 'utf8'), ts.ScriptTarget.Latest, true);
  let save;
  function visit(n) {
    if (ts.isFunctionDeclaration(n) && n.name?.text === 'saveApp') save = n.getText(source);
    ts.forEachChild(n, visit);
  }
  visit(source);
  assert.ok(save);
  for (const ok of [true, false]) {
    const calls = [], exports = {};
    let status = '', error = '';
    const context = {exports, modelPath: '/api/ventures/v/model-apps', currentOwner: () => true,
      verifiedSessionEpoch: () => 1, verifiedSessionSubject: () => 'owner', saving: {current: false},
      setSavingId() {}, setSaveNote: value => status = value, setError: value => error = value,
      downloadFile: async (...args) => {calls.push(args); return ok;}};
    vm.runInNewContext(ts.transpileModule(save+';exports.save=saveApp;', {compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText, context);
    const app = {id:'doc_a',title:'Invoice / checker'};
    await Promise.all([exports.save(app),exports.save(app)]);
    assert.deepEqual(calls, [['/api/ventures/v/model-apps/doc_a.zip', 'Supymem-Invoice-checker.zip']]);
    assert.equal(Boolean(status), ok);
    assert.equal(Boolean(error), !ok);
  }
});

const nodes = n => Array.isArray(n) ? n.flatMap(nodes) : n?.props ? [n, ...nodes(n.props.children)] : [];
const label = n => Array.isArray(n) ? n.map(label).join('') : n?.props ? label(n.props.children) : String(n ?? '');
const flush = () => new Promise(resolve => setImmediate(resolve));

// Mount the real workspace with synthetic receipts. Replay only timers that were actually scheduled.
async function workspace(apps, orders = []) {
  const window = new EventTarget(), document = new EventTarget();
  document.getElementById = () => null;
  const timers = new Map(), reads = [], posts = [], files = [], hooks = [], effects = [];
  let cursor, timer = 0;
  window.setTimeout = window.setInterval = (fn, ms) => { timers.set(++timer, {fn, ms}); return timer; };
  window.clearTimeout = window.clearInterval = id => timers.delete(id);
  const react = {
    useRef(value) { return hooks[cursor++] ??= {current: value}; },
    useState(value) {
      const i = cursor++;
      if (!(i in hooks)) hooks[i] = typeof value === 'function' ? value() : value;
      return [hooks[i], next => {hooks[i] = typeof next === 'function' ? next(hooks[i]) : next;}];
    },
    useEffect(fn, deps) {
      const i = cursor++;
      if (!hooks[i] || deps.some((v, j) => v !== hooks[i].deps[j])) {
        effects.push(() => {hooks[i]?.cleanup?.(); hooks[i] = {deps, cleanup: fn()};});
      }
    },
  };
  const current = {apps, orders};
  const client = {verifiedSessionSubject: () => 'usr_test', verifiedSessionEpoch: () => current.epoch ?? 1,
    ensureSession: async () => ({ok:true}), downloadFile: async path => {files.push(path); return true;},
    api: async (path, init) => {
      if (init?.method === 'POST') {posts.push([path, JSON.parse(init.body)]); return {ok:true};}
      reads.push(path);
      return {ok:true, data: path.endsWith('/model-apps') ? await current.apps : {orders: current.orders}};
    }};
  const modules = {react, '@/lib/client': client, 'next/link': {default:'a'}, 'next/navigation': {},
    '@/lib/loopProgress': {codingToolLabel:v=>v, safeLoopText:v=>v}, '@/lib/localMode': {}, '@/lib/apiFailure': {},
    '@/lib/chatRouteAction': {}, '@/components/layout/AppShell': {AppShell:'shell'},
    '@/components/builds/BuildWithTool': {BuildWithTool:'tools'}, '@/components/builds/PilotPanel': {PilotPanel:'pilot'},
    '@/components/primitives/ErrorNotice': {ErrorNotice:'error'}, './builds.css': {}};
  const source = readFileSync(__dirname + '/page.tsx','utf8') + '\nexport {LocalBuildWorkspace};';
  const code = ts.transpileModule(source, {compilerOptions:{target:ts.ScriptTarget.ES2022,
    module:ts.ModuleKind.CommonJS, jsx:ts.JsxEmit.ReactJSX}}).outputText;
  const exports = {};
  vm.runInNewContext(code, {exports, require:id=>modules[id] ?? require(id), document, window, queueMicrotask, AbortSignal});
  let ventureId = 'ven_quotes';
  const render = () => {
    cursor = 0;
    const tree = exports.LocalBuildWorkspace({ventureId});
    effects.splice(0).forEach(run => run());
    return nodes(tree);
  };
  const settle = async () => { await flush(); render(); await flush(); return render(); };
  render(); await settle();
  return {current, reads, files, posts, window, document, render, settle, timers,
    async revisit(id='ven_quotes') {
      hooks.forEach(hook => hook?.cleanup?.());
      hooks.length = 0;
      ventureId = id;
      render(); await settle();
    },
    tick() { for (const [id, job] of timers) {timers.delete(id); job.fn();} },
    event(ventureId) { window.dispatchEvent(new CustomEvent('supymem:builds-changed', {detail:{ventureId}})); },
    button: name => render().find(node => node.type === 'button' && label(node) === name)?.props,
    field: () => render().find(node => node.type === 'textarea').props,
  };
}

test('a finished chat, return or pilot refreshes the app list and keeps the exact unsent revision', async () => {
  const first = {id:'doc_a', title:'Quotes'};
  const page = await workspace([first]);
  assert.equal(page.timers.size, 0);
  page.button('Revise').onClick();
  page.field().onChange({target:{value:'Add sales tax'}});
  const count = () => page.reads.filter(path=>path.endsWith('/model-apps')).length;
  page.event('ven_other'); await page.settle();
  assert.equal(count(), 1);
  page.current.apps = [{id:'doc_b',title:'Quotes v2',previous:first.id}, first];
  page.event('ven_quotes'); await page.settle();
  assert.equal(count(), 2);
  assert.ok(page.render().some(n => n.type==='strong' && label(n).includes('Quotes v2')));
  page.document.hidden = true;
  page.window.dispatchEvent(new Event('focus')); await page.settle();
  assert.equal(count(), 2);
  page.document.hidden = false;
  page.document.dispatchEvent(new Event('visibilitychange'));
  page.window.dispatchEvent(new Event('focus')); await page.settle();
  assert.equal(count(), 3);
  page.render().find(n => n.type === 'pilot').props.onRevision('doc_c');
  await page.settle();
  assert.equal(count(), 4);
  assert.match(label(page.render()[0]), /Revise Quotes #1/);
  assert.equal(page.field().value, 'Add sales tax');
  await page.button('Build new version').onClick(); await page.settle();
  assert.deepEqual(page.posts, [['/api/ventures/ven_quotes/model-apps', {prompt:'Add sales tax',revise_id:'doc_a'}]]);
});

test('independent apps stay visible, previous and older-idea versions remain downloadable, failed founder check holds release', async () => {
  const page = await workspace([
    {id:'doc_c',title:'Quote v2',previous:'doc_a',check:{verified:true,expected:'$100',steps:[],message:'Example passed'},
      founder_check:{verified:false,message:'Could not verify discounts.'}},
    {id:'doc_b',title:'Invoices'}, {id:'doc_a',title:'Quote v1'}, {id:'doc_old',title:'Scheduling',archived_idea:true},
  ]);
  const tree = page.render();
  const history = tree.find(n=>n.type==='details' && /Earlier versions/.test(label(n)));
  const archive = tree.find(n=>n.type==='details' && /Earlier ideas/.test(label(n)));
  assert.ok(history && archive);
  assert.match(label(history), /Quote v1/);
  assert.match(label(archive), /Scheduling/);
  assert.doesNotMatch(label(history)+label(archive), /Invoices|Quote v2/);
  assert.match(label(tree[0]), /Hold release.*Could not verify discounts/);
  assert.doesNotMatch(label(tree[0]), /No connected tool builds yet/);
  assert.equal(tree.filter(n=>n.type==='button' && label(n)==='Open app').length,4);
  assert.ok(!tree.find(n=>n.type==='pilot').props.apps.some(app=>app.id==='doc_old'));
  assert.doesNotMatch(label(archive), /Revise/);
  assert.match(label(tree[0]), /#4 from #2/);
  for (const group of [history,archive]) {
    nodes(group).find(n=>n.type==='button' && label(n)==='Download app and source').props.onClick();
    await page.settle();
  }
  assert.deepEqual(page.files.map(p=>p.split('/').at(-1)), ['doc_a.zip','doc_old.zip']);
});

test('only live coding orders poll, and a late app read cannot replace a newer result', async () => {
  let finish;
  const page = await workspace(new Promise(resolve=>{finish=resolve;}), [{id:'dwo_demo',state:'claimed'}]);
  const toolRefresh = () => page.render().find(node=>node.type==='tools').props.refresh;
  const before = toolRefresh();
  assert.equal(page.timers.size, 1);
  assert.match(label(page.render()[0]), /Build in progress/);
  page.current.orders = [{id:'dwo_demo',state:'completed'}];
  page.tick(); await page.settle();
  assert.equal(page.timers.size, 0);
  const history = page.render().find(n => n.type === 'details' && /Past coding builds/.test(label(n)));
  assert.ok(nodes(history).some(n => n.props.href?.endsWith('/dwo_demo')));
  page.current.apps = [{id:'doc_current',title:'Current result'}];
  page.event('ven_quotes'); await page.settle();
  finish([{id:'doc_old',title:'Stale result'}]); await page.settle();
  assert.match(label(page.render()[0]), /Current result/);
  assert.doesNotMatch(label(page.render()[0]), /Stale result/);
  assert.equal(toolRefresh(), before);
});

test('returning from chat restores only this founder’s unsent brief and never retargets a revision', async () => {
  const first = {id:'doc_a',title:'Quotes'};
  const page = await workspace([first]);
  page.button('Revise').onClick();
  page.field().onChange({target:{value:'Add discounts'}});
  page.render();
  await page.revisit('ven_other');
  assert.equal(page.field().value, '');
  page.current.apps = [{id:'doc_b',title:'Invoices'}, {...first,archived_idea:true}];
  await page.revisit();
  assert.equal(page.field().value, 'Add discounts');
  assert.equal(page.button('Build new version').disabled, true);
  await page.button('Build new version').onClick(); await page.settle();
  assert.equal(page.posts.length, 0);
  assert.match(label(page.render()[0]), /earlier idea/);
  page.button('Revise').onClick();
  assert.equal(page.button('Build new version').disabled, false);
  await page.button('Build new version').onClick(); await page.settle();
  await page.revisit();
  assert.equal(page.field().value, '');
  assert.equal(page.posts.length, 1);
  assert.equal(page.posts[0][1].revise_id, 'doc_b');
  page.field().onChange({target:{value:'Keep private'}});
  page.render();
  page.current.epoch = 2;
  await page.revisit();
  assert.equal(page.field().value, '');
});
