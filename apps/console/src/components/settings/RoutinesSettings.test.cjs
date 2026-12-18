const assert = require('node:assert/strict');
const test = require('node:test');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');
const jsx = (type, props) => typeof type === 'function' ? type(props) : { type, props: props || {} };
const nodes = tree => Array.isArray(tree) ? tree.flatMap(nodes) : !tree || typeof tree !== 'object' ? [] : [tree, ...nodes(tree.props?.children)];
const tick = () => new Promise(resolve => setImmediate(resolve));

function harness(domain, local = false) {
  const events = [];
  const activity = {changes: 0, changed() {this.changes++;}};
  let observer, pendingRead;
  let off = [], configOK = true;
  const slots = [], effects = [], calls = [], exports = {}, listeners = new Map();
  let cursor = 0, subject = `founder_${domain}`, epoch = 1, flag = true, succeed = true, pending = null;
  const props = { ventureId: `venture_${domain}`, workspaceId: `workspace_${domain}` };
  let saved = { id: `routine_${domain}`, title: `Saved ${domain} summary`, state: 'submitted', timezone: 'UTC',
    quiet_hours: { start: '22:00', end: '08:00' }, next_fire_at: '2026-11-06T09:00:00Z' };
  const react = {
    useState(initial) { const index = cursor++; if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => { slots[index] = typeof value === 'function' ? value(slots[index]) : value; }]; },
    useRef(initial) { const index = cursor++; return slots[index] ||= { current: initial }; },
    useEffect(callback, deps) { const index = cursor++, prior = slots[index];
      if (!prior || deps.some((value, offset) => value !== prior.deps[offset])) {
        prior?.cleanup?.(); slots[index] = { deps }; effects.push(() => { slots[index].cleanup = callback(); });
      } },
  };
  vm.runInNewContext(ts.transpileModule(readFileSync(`${__dirname}/RoutinesSettings.tsx`, 'utf8'), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText, { exports, CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options?.detail; } },
    window: { dispatchEvent: event => events.push(event), addEventListener: (name, callback) => listeners.set(name, callback), removeEventListener: name => listeners.delete(name) },
    FormData: class { constructor(values) { this.values = values; } get(name) { return this.values[name]; } },
    require: name => name === 'react' ? react : name === 'react/jsx-runtime' ? { jsx, jsxs: jsx }
      : name.endsWith('/ErrorNotice') ? { ErrorNotice: ({ error }) => error ? { type: 'p', props: { role: 'alert', children: error } } : null } : {
      useActivityRefresh: () => activity,
      watchActivity(feed, callback, initial, {reconcile}) {
        assert.equal(feed, activity); assert.equal(initial, false); assert.equal(reconcile, true);
        observer = callback;
        return () => {observer = null;};
      },
      useLocalMode: () => local, verifiedSessionSubject: () => subject, verifiedSessionEpoch: () => epoch,
      api: async (url, options) => {
        calls.push({ url, options });
        if (url === '/api/local/capabilities') return {ok: configOK, data: {capabilities:
          ['routines', 'content', 'background_work'].map(name => ({name, state: off.includes(name) ? 'off' : 'ready'}))}};
        if (url === '/api/ui-config') return { ok: configOK, data: flag ? { routines_v1: true } : {} };
        if (!options && pendingRead) return new Promise(resolve => { pendingRead.finish = () => resolve({ok:true, data:{items: [pendingRead.item]}}); });
        if (!options) return { ok: succeed, data: { items: saved ? [saved] : [] } };
        if (pending) return new Promise(resolve => { pending.resolve = resolve; });
        if (!succeed) return { ok: false };
        if (options.method === 'DELETE') saved = null;
        else if (url.endsWith('/resume')) saved = {...saved, state: 'submitted', next_fire_at: '2026-12-31T09:00:00Z'};
        else if (options.method === 'POST' && url.endsWith('/routines')) saved = {
          ...JSON.parse(options.body), title: 'Private founder review', id: 'review1', conversation_id: 'chat1',
          quiet_hours: {start:'22:00', end:'08:00'}, state: 'submitted', next_fire_at: '2026-12-31T09:00:00Z'};
        else saved = { ...saved, ...(options.method === 'POST' ? { state: 'paused', next_fire_at: null } : JSON.parse(options.body)) };
        return { ok: true, data: saved };
      },
    } });
  const render = () => { cursor = 0; const tree = exports.RoutinesSettings(props); while (effects.length) effects.shift()(); return tree; };
  return { render, calls, props, listeners, events, activity,
    refresh: () => observer?.(), deferRead() {pendingRead = {item: saved}; return pendingRead;},
    off(...names) { off = names; }, breakConfig() {configOK = false;}, clear() { saved = null; }, saved(values) { saved = {...saved, ...values}; },
    setFlag(value) { flag = value; }, setSuccess(value) { succeed = value; },
    defer() { pending = {}; return pending; },
    switchFounder() { subject = `other_${domain}`; epoch++; },
  };
}

test('routine guidance explains how to get a fresh private review after a pilot', async () => {
  const app = harness('home_cooks', true);
  app.saved({ title: 'Private founder review' });
  app.render(); await tick();
  assert.ok(nodes(app.render()).some(node => node.type === 'p' && /Add pilot result.*new private review/.test(node.props.children)));
});

test('17: you can reread a routine after an uncertain change without replaying it', async () => {
  for (const domain of ['warehouse_operators', 'home_cooks']) {
    const app = harness(domain); app.render(); await tick(); app.setSuccess(false);
    nodes(app.render()).find(node => node.props['aria-label'] === `Pause Saved ${domain} summary`).props.onClick(); await tick();
    const writes = app.calls.filter(call => call.options).length;
    app.setSuccess(true); nodes(app.render()).find(node => node.props.children === 'Refresh saved status').props.onClick();
    app.render(); await tick(); assert.equal(app.calls.filter(call => call.options).length, writes);
    assert.equal(nodes(app.render()).some(node => node.props.role === 'alert'), false);
    assert.equal(nodes(app.render()).filter(node => node.type === 'li').length, 1);
  }
});

test('routine settings save timezone and quiet hours and confirm pause/delete for unrelated audiences', async () => {
  for (const domain of ['warehouse_operators', 'home_cooks']) {
    const env = harness(domain);
    env.render(); await tick();
    assert.equal(nodes(env.render()).filter(node => node.type === 'li').length, 1);
    assert.equal(nodes(env.render()).filter(node => node.props.type === 'time').length, 2);
    const form = nodes(env.render()).find(node => node.type === 'form');
    form.props.onSubmit({ preventDefault() {}, currentTarget: { timezone: 'Asia/Kolkata', start: '21:30', end: '07:15' } });
    await tick();
    assert.deepEqual(JSON.parse(env.calls.at(-1).options.body), { timezone: 'Asia/Kolkata', quiet_hours: { start: '21:30', end: '07:15' } });
    assert.equal(nodes(env.render()).find(node => node.props.name === 'timezone').props.defaultValue, 'Asia/Kolkata');
    const pause = () => nodes(env.render()).find(node => node.props['aria-label'] === `Pause Saved ${domain} summary`);
    env.setSuccess(false); pause().props.onClick(); await tick();
    assert.equal(pause().props.disabled, false);
    assert.ok(nodes(env.render()).some(node => node.props.role === 'alert'));
    env.setSuccess(true); pause().props.onClick(); await tick();
    assert.equal(pause().props.disabled, true);
    assert.ok(env.calls.at(-1).url.endsWith('/pause'));
    nodes(env.render()).find(node => node.props['aria-label'] === `Delete Saved ${domain} summary`).props.onClick(); await tick();
    assert.equal(env.calls.at(-1).options.method, 'DELETE');
    assert.equal(nodes(env.render()).filter(node => node.type === 'li').length, 0);
  }
  assert.equal((readFileSync(`${__dirname}/VentureSettings.tsx`, 'utf8').match(/<RoutinesSettings workspaceId=\{workspaceId\} ventureId=\{ventureId\}/g) || []).length, 2);
});

test('flag-off is invisible and switched founders cannot receive stale routine responses', async () => {
  for (const domain of ['freight_teams', 'fitness_members']) {
    const env = harness(domain);
    env.setFlag(false); env.render(); await tick();
    assert.equal(env.render(), null);
    assert.equal(env.calls.filter(call => call.url.includes('/routines')).length, 0);
    env.setFlag(true); env.listeners.get('supymem-session-changed')(); await tick();
    assert.equal(nodes(env.render()).filter(node => node.type === 'li').length, 1);
    const pending = env.defer();
    nodes(env.render()).find(node => node.props['aria-label'] === `Delete Saved ${domain} summary`).props.onClick();
    await tick(); env.setFlag(false); env.switchFounder();
    assert.equal(env.render(), null);
    pending.resolve({ ok: true }); await tick();
    assert.equal(env.render(), null);
    assert.equal(nodes(env.render()).filter(node => node.type === 'li').length, 0);
  }
});

test('a retained routine handler cannot write after an account switch before rerender', async () => {
  for (const domain of ['retail_teams', 'garden_clubs']) {
    const env = harness(domain);
    env.render(); await tick();
    const retained = nodes(env.render()).find(node => node.props['aria-label'] === `Pause Saved ${domain} summary`).props.onClick;
    const before = env.calls.length;
    env.switchFounder(); retained(); await tick();
    assert.equal(env.calls.length, before);
    assert.equal(env.render(), null);
  }
});

const find = (h, label) => nodes(h.render()).find(n => n.props['aria-label'] === label || n.props.children === label);
test('a private daily review requires a deliberate schedule, shows costs and opens the saved thread', async () => {
  const h = harness('ledger', true);
  h.clear(); h.render(); await tick();
  const form = find(h, 'Schedule daily founder review');
  assert.ok(form);
  assert.ok(nodes(form).some(n => n.type === 'p' && /model.*budget/i.test(n.props.children)));
  assert.ok(nodes(form).some(n => n.props.name === 'time' && n.props.required));
  assert.equal(h.calls.filter(c => c.options).length, 0);
  const submit = () => form.props.onSubmit({ preventDefault() {}, currentTarget: {time: '10:30', timezone: 'Asia/Kolkata'} });
  submit(); submit(); await tick();
  assert.equal(h.calls.filter(c => c.options).length, 1);
  assert.deepEqual(JSON.parse(h.calls.at(-1).options.body), {goal:'Every day at 10:30 run a founder review', timezone:'Asia/Kolkata'});
  assert.equal(find(h, 'Schedule daily founder review'), undefined);
  const open = find(h, 'Open private chat').props.onClick;
  open();
  assert.equal(h.events[0].type, 'supymem:routines-changed');
  assert.equal(h.events[1].type, 'supymem:chat-jump');
  assert.equal(h.events[1].detail.id, 'chat1');
  assert.equal(h.events[1].detail.ventureId, h.props.ventureId);
  const pause = find(h, 'Pause Private founder review');
  pause.props.onClick(); await tick();
  const resume = find(h, 'Resume Private founder review');
  assert.equal(resume.props.disabled, false);
  resume.props.onClick(); resume.props.onClick(); await tick();
  assert.equal(h.calls.filter(c => c.url.endsWith('/resume')).length, 1);
  assert.ok(find(h, 'Pause Private founder review'));
  h.switchFounder(); open(); resume.props.onClick(); await tick();
  assert.equal(h.events.filter(event => event.type === 'supymem:chat-jump').length, 1);
  assert.equal(h.events.filter(event => event.type === 'supymem:routines-changed' && event.detail.ventureId === h.props.ventureId).length, 3);
  assert.equal(h.calls.filter(c => c.url.endsWith('/resume')).length, 1);
});
test('disabled local routines still reveal saved work and allow pause without enabling any feature', async () => {
  const h = harness('ledger', true);
  h.setFlag(false); h.off('routines'); h.render(); await tick();
  assert.ok(find(h, 'Pause Saved ledger summary'));
  assert.ok(nodes(h.render()).some(n => n.props.href === '/settings/local/capabilities#routines-title'));
  assert.equal(find(h, 'Schedule daily founder review'), undefined);
  find(h, 'Pause Saved ledger summary').props.onClick(); await tick();
  assert.equal(find(h, 'Resume Saved ledger summary').props.disabled, true);
  assert.equal(h.calls.filter(c => c.options).length, 1);
});
test('setup or load failures do not masquerade as empty schedules', async () => {
  const h = harness('ledger', true);
  h.breakConfig(); h.render(); await tick();
  assert.ok(find(h, 'Refresh saved status'));
  assert.equal(find(h, 'Schedule daily founder review'), undefined);
  const app = harness('service', true);
  app.off('background_work'); app.render(); await tick();
  assert.equal(find(app, 'Schedule daily founder review'), undefined);
  assert.ok(nodes(app.render()).some(n => n.props.href === '/settings/local/capabilities#background_work-title'));
});

test('a due private review advances the displayed day and refreshes tasks without reloading settings', async () => {
  const h = harness('menus', true);
  h.saved({title: 'Private founder review', next_fire_at: new Date(Date.now()-1000).toISOString()});
  h.render(); await tick(); h.render();
  const tomorrow = new Date(Date.now()+86400000);
  h.saved({next_fire_at: tomorrow.toISOString()});
  await h.refresh();
  assert.ok(find(h, 'Next check ' + tomorrow.toLocaleString(undefined, {dateStyle:'medium', timeStyle:'short', timeZone:'UTC'}) + ' (UTC)'));
  assert.equal(h.activity.changes, 1);
  await h.refresh();
  assert.equal(h.calls.length, 3);
  assert.ok(h.calls.every(c => !c.options));
});

test('pause refreshes scheduled tasks and outranks an older schedule read', async () => {
  const h = harness('menus', true);
  h.saved({title: 'Private founder review', next_fire_at: new Date(Date.now()-1000).toISOString()});
  h.render(); await tick();
  const pause = find(h, 'Pause Private founder review');
  const old = h.deferRead(), pending = h.refresh();
  pause.props.onClick(); await tick();
  assert.equal(h.activity.changes, 1);
  old.finish(); await pending;
  assert.ok(find(h, 'Paused'));
  assert.ok(find(h, 'Resume Private founder review'));
  assert.equal(h.activity.changes, 1);
});

test('chat changes refresh an open sidebar before a future check and while paused, without replaying writes', async () => {
  const h = harness('invoices', true);
  h.clear(); h.render(); await tick();
  assert.ok(find(h, 'Schedule daily founder review'));
  const changed = async (ventureId = h.props.ventureId) => {
    h.listeners.get('supymem:routines-changed')?.({detail: {ventureId}});
    h.render(); await tick();
  };
  const next_fire_at = new Date(Date.now() + 86400000).toISOString();
  h.saved({id:'review', title:'Private founder review', state:'submitted', next_fire_at, timezone:'UTC', quiet_hours:{start:'22:00',end:'08:00'}});
  await changed('other');
  assert.equal(h.calls.length, 2);
  await changed();
  assert.ok(find(h, 'Pause Private founder review'));
  h.saved({state:'paused', next_fire_at:null});
  await changed();
  assert.ok(find(h, 'Paused'));
  assert.ok(find(h, 'Resume Private founder review'));
  h.saved({state:'submitted', next_fire_at});
  await changed();
  assert.ok(find(h, 'Pause Private founder review'));
  h.clear(); await changed();
  assert.ok(find(h, 'Schedule daily founder review'));
  assert.ok(h.calls.every(call => !call.options));
});

test('a chat update during a sidebar write reconciles after the write without repeating it', async () => {
  const h = harness('contracts', true);
  h.saved({title: 'Private founder review'});
  h.render(); await tick();
  const pending = h.defer();
  find(h, 'Pause Private founder review').props.onClick();
  h.listeners.get('supymem:routines-changed')({detail: {ventureId: h.props.ventureId}});
  assert.equal(find(h, 'Pause Private founder review').props.disabled, true);
  h.clear();
  pending.resolve({ok: true, data: {id: 'routine_contracts', title: 'Private founder review', state: 'paused',
    timezone: 'UTC', quiet_hours: {start:'22:00', end:'08:00'}}});
  await tick(); h.render(); await tick();
  assert.ok(find(h, 'Schedule daily founder review'));
  assert.equal(h.calls.filter(call => call.options).length, 1);
});
