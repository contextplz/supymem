const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

test('your empty saved idea gives you a direct next action across domains', () => {
  const page = readFileSync(join(__dirname, 'page.tsx'), 'utf8');
  const fragment = page.match(/!loading && !error && !page && (.+)}\n/)[1];
  for (const ventureId of ['ven_invoice', 'ven_walks']) {
    const exports = {}, jsx = (type, props) => ({type, props});
    vm.runInNewContext(ts.transpileModule(`export default function Empty() { return ${fragment}; }`, {compilerOptions: {
      module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
    }}).outputText, {exports, ventureId, encodeURIComponent, ChatAnchor: 'a', require: () => ({jsx, jsxs: jsx})});
    const link = nodes(exports.default()).find(node => node.type === 'a');
    assert.ok(Object.hasOwn(link.props, 'data-chat-route-native'), 'the questionnaire link must bypass chat route rewrites');
    assert.equal(link.props.href, `/v/${ventureId}/idea`);
    assert.equal(link.props.children, 'Open Idea and describe what you want to build.');
  }
});

function nodes(tree) {
  if (!tree) return [];
  if (Array.isArray(tree)) return tree.flatMap(nodes);
  return typeof tree === "object" ? [tree, ...nodes(tree.props?.children)] : [];
}

test('a confirmed idea renders from its saved revision without a generated report', async () => {
  const output = ts.transpileModule(readFileSync(join(__dirname, 'page.tsx'), 'utf8'), {compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
  }}).outputText;
  const jsx = (type, props) => typeof type === 'function' ? type(props) : {type, props};
  for (const [ventureId, problem, goal, audienceFields] of [
    ['ven_lab', 'Sample handoffs are late', {goal: 'Log every handoff'}, {audience: 'Lab coordinators'}],
    ['ven_garden', 'Seedlings dry out while away', {desired_outcome: 'Share watering reminders'}, {customer: 'First-time gardeners'}],
  ]) {
    const path = `/api/ventures/${ventureId}`;
    const fixtures = {
      [path]: {name: 'Idea', workspace_id: 'ws_fixture'},
      [`${path}/idea-page`]: {page: null, updated_at: null},
      [`${path}/idea/sessions`]: {items: [{id: 'discarded', state: 'abandoned'}, {id: 'saved', state: 'confirmed'}]},
      [`${path}/idea/sessions/saved`]: {id: 'saved', workspace_id: 'ws_fixture', venture_id: ventureId, state: 'confirmed',
        current_revision: {summary: 'Saved summary', structured: {problem, ...goal, ...audienceFields}}},
    };
    const exports = {}, states = [], prefills = [];
    let cursor = 0, load;
    vm.runInNewContext(output, {exports, require(id) {
      if (id === 'react/jsx-runtime') return {jsx, jsxs: jsx};
      if (id === 'react') return {useEffect: effect => { load ??= effect; }, useState(initial) {
        const index = cursor++;
        if (!(index in states)) states[index] = initial;
        return [states[index], value => { states[index] = value; }];
      }};
      if (id === 'next/navigation') return {useParams: () => ({ventureId})};
      if (id.endsWith('/client')) return {verifiedSessionEpoch: () => 1, ensureSession: async () => {}, api: async url => ({ok: url in fixtures, data: fixtures[url]})};
      if (id.endsWith('/format')) return {shortTitle: value => value};
      if (id.endsWith('/chatPrefill')) return {prefillChat: value => prefills.push(value)};
      return new Proxy({}, {get: (_target, name) => String(name)});
    }});
    exports.default();
    load();
    await new Promise(setImmediate);
    cursor = 0;
    const tree = exports.default();
    const rendered = JSON.stringify(tree);
    for (const value of ['Saved summary', 'Confirmed', problem, ...Object.values(goal), ...Object.values(audienceFields)]) {
      assert.ok(rendered.includes(value), `${ventureId}: ${value}`);
    }
    assert.doesNotMatch(rendered, /no saved idea summary/);
    const edit = nodes(tree).find(node => node.type === 'button' && node.props.children === 'Edit');
    edit.props.onClick();
    assert.match(prefills[0], /^Correction: /);
  }
});

test('21: missing target customers give you a general way to describe them without inventing an audience', () => {
  for (const audience of ['Hospital supply teams', 'Birdwatching clubs']) for (const current of [[], [audience]]) {
    const states = [{scope: JSON.stringify(['ven_domain', 1])}, {summary: '', customers: {current}}, 0, false, ''], prefills = [], exports = {};
    let cursor = 0; const jsx = (type, props) => typeof type === 'function' ? type(props) : {type, props};
    vm.runInNewContext(ts.transpileModule(readFileSync(join(__dirname, 'page.tsx'), 'utf8'), {compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
    }}).outputText, {exports, require(id) {
      if (id === 'react/jsx-runtime') return {jsx, jsxs: jsx};
      if (id === 'react') return {useState: () => [states[cursor++], () => {}], useEffect() {}};
      if (id === 'next/navigation') return {useParams: () => ({ventureId: 'ven_domain'})};
      if (id.endsWith('/client')) return {verifiedSessionEpoch: () => 1};
      if (id.endsWith('/chatPrefill')) return {prefillChat: text => prefills.push(text)};
      return new Proxy({}, {get: (_target, name) => String(name)});
    }});
    const tree = exports.default(), ask = nodes(tree).find(node => node.props?.children === 'Tell Charlie the customers');
    assert.equal(Boolean(ask), current.length === 0); assert.doesNotMatch(JSON.stringify(tree), /"unknown"/);
    if (ask) {ask.props.onClick(); assert.equal(prefills.length, 1); assert.match(prefills[0], /who my idea is for/); assert.equal(prefills[0].includes(audience), false);}
  }
});

test("What we know renders each domain's recorded result as an experiment link", () => {
  for (const [ventureId, audience] of [["ven_dispatch", "freight dispatchers"], ["ven_hiking", "weekend hikers"]]) {
    const result = { text: `supported: ${audience} reported the problem | 3 recorded sources`,
      href: `/v/${ventureId}/experiments?experiment_id=exp_recorded` };
    const states = [{scope: JSON.stringify([ventureId, 1])}, { summary: `An offer for ${audience}`, what_we_know: [result] }, null, false, ""];
    let cursor = 0;
    const exports = {};
    const jsx = (type, props) => typeof type === "function" ? type(props) : { type, props };
    const output = ts.transpileModule(readFileSync(join(__dirname, "page.tsx"), "utf8"), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
    }).outputText;
    vm.runInNewContext(output, { exports, require(id) {
      if (id === "react") return { useState: () => [states[cursor++], () => {}], useEffect() {} };
      if (id === "react/jsx-runtime") return { jsx, jsxs: jsx };
      if (id === "next/navigation") return { useParams: () => ({ ventureId }) };
      if (id.endsWith("/client")) return {verifiedSessionEpoch: () => 1};
      if (id.endsWith(".css")) return {default:{}};
      if (id.endsWith("AppShell")) return { AppShell: props => jsx("main", props) };
      if (id.endsWith("ErrorNotice")) return { ErrorNotice: () => null };
      if (id.endsWith("ChatLink")) return { ChatAnchor: props => jsx("a", props) };
      return {};
    } });
    const rendered = nodes(exports.default());
    assert.ok(rendered.some(node => node.type === "h3" && node.props.children === "What we know"));
    const link = rendered.find(node => node.type === "a" && node.props.href === result.href);
    assert.equal(link.props.children, result.text);
    assert.ok(rendered.some(node => node.type === "p" && node.props.children === `An offer for ${audience}`));
    const routes = {};
    const routeOutput = ts.transpileModule(readFileSync(join(__dirname, "../../../../../lib/chatRouteAction.ts"), "utf8"), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText;
    vm.runInNewContext(routeOutput, { exports: routes, URL, require: name => require(join(__dirname, '../../../../../lib', name)) });
    const action = routes.homeRouteAction(result.href, ventureId);
    assert.equal(action.action, "experiment.list");
    assert.equal(action.payload.experiment_id, "exp_recorded");
  }
});

test('06: you can retry a failed saved idea read without repeating any mutation', async () => {
  for (const domain of ['Factory scheduling', 'Community picnics']) {
    const slots = [], effects = [], requests = [], exports = {}; let cursor = 0, succeed = false;
    const jsx = (type, props) => typeof type === 'function' ? type(props) : {type, props};
    vm.runInNewContext(ts.transpileModule(readFileSync(join(__dirname, 'page.tsx'), 'utf8'), {
      compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX},
    }).outputText, {exports, require(id) {
      if (id === 'react/jsx-runtime') return {jsx, jsxs: jsx};
      if (id === 'react') return {useState(initial) {const index = cursor++; if (!(index in slots)) slots[index] = initial;
        return [slots[index], value => {slots[index] = typeof value === 'function' ? value(slots[index]) : value;}];},
        useEffect(callback, deps) {const index = cursor++; if (!slots[index] || deps.some((value, offset) => slots[index].deps[offset] !== value)) {
          slots[index]?.cleanup?.(); slots[index] = {deps}; effects.push(() => {slots[index].cleanup = callback();});}}};
      if (id === 'next/navigation') return {useParams: () => ({ventureId: 'ven_domain'})};
      if (id.endsWith('/client')) return {verifiedSessionEpoch: () => 1, ensureSession: async () => {}, api: async (path, options) => {
        requests.push({path, options}); return path.endsWith('/idea-page') ? {ok: succeed, data: {page: {summary: domain}}} : {ok: true, data: {name: domain}};}};
      if (id.endsWith('/format')) return {shortTitle: value => value};
      if (id.endsWith('/apiFailure')) return {apiFailure: () => 'Couldn’t load your idea.'};
      return new Proxy({}, {get: (_target, name) => String(name)});
    }});
    const render = () => {cursor = 0; const tree = exports.default(); effects.splice(0).forEach(effect => effect()); return tree;};
    render(); await new Promise(resolve => setImmediate(resolve));
    const retry = nodes(render()).find(node => node.props?.children === 'Try again');
    assert.equal(retry.props.disabled, false); succeed = true; retry.props.onClick(); render();
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(nodes(render()).some(node => node.props?.children === domain));
    assert.equal(requests.filter(request => request.path.endsWith('/idea-page')).length, 2);
    assert.ok(requests.every(request => !request.options));
  }
});

function screen(read) {
  const slots = [], effects = [], requests = [], exports = {}, window = new EventTarget();
  let cursor = 0, epoch = 1, ventureId = 'ven_one';
  const jsx = (type, props) => typeof type === 'function' ? type(props) : {type, props};
  const output = ts.transpileModule(readFileSync(join(__dirname, 'page.tsx'), 'utf8'), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX},
  }).outputText;
  vm.runInNewContext(output, {exports, window, require(id) {
    if (id === 'react/jsx-runtime') return {jsx, jsxs: jsx};
    if (id === 'react') return {useState(initial) {
      const index = cursor++; if (!(index in slots)) slots[index] = initial;
      return [slots[index], value => {slots[index] = typeof value === 'function' ? value(slots[index]) : value;}];
    }, useEffect(fn, deps) {
      const index = cursor++;
      if (!slots[index] || deps.some((value, offset) => slots[index].deps[offset] !== value)) {
        slots[index]?.cleanup?.(); slots[index] = {deps}; effects.push(() => { slots[index].cleanup = fn(); });
      }
    }};
    if (id === 'next/navigation') return {useParams: () => ({ventureId})};
    if (id.endsWith('/client')) return {ensureSession: async () => {}, verifiedSessionEpoch: () => epoch,
      api: async (path, options) => {
        assert.equal(options, undefined);
        requests.push(path);
        if (path.endsWith('/idea/sessions')) return {ok:true, data:{items:[]}};
        return read(path);
      }};
    if (id.endsWith('/format')) return {shortTitle: value => value};
    if (id.endsWith('/apiFailure')) return {apiFailure: () => 'Couldn’t load your idea.'};
    if (id.endsWith('/ChatLink')) return {ChatAnchor:'a'};
    return new Proxy({}, {get: (_target, name) => String(name)});
  }});
  function render() {
    cursor = 0;
    const tree = exports.default();
    effects.splice(0).forEach(effect => effect());
    return tree;
  }
  return {render, requests, focus: () => window.dispatchEvent(new Event('focus')),
    switchOwner() {epoch++; window.dispatchEvent(new Event('supymem-session-changed'));},
    switchVenture() {ventureId = 'ven_two';}};
}
const flush = () => new Promise(setImmediate);

test('22: your saved idea read starts with its title read and survives unavailable optional metadata', async () => {
  for (const domain of ['Factory scheduling', 'Community picnics']) {
    let finish;
    const view = screen(path => path.endsWith('/idea-page') ? {ok:true, data:{page:{summary:domain}}}
      : new Promise((_resolve, reject) => { finish = reject; }));
    view.render(); await flush();
    assert.deepEqual(view.requests, ['/api/ventures/ven_one', '/api/ventures/ven_one/idea-page']);
    finish(new Error('offline')); await flush();
    assert.equal(view.requests.at(-1), '/api/ventures/ven_one/idea/sessions');
    const rendered = JSON.stringify(view.render());
    assert.ok(rendered.includes(domain));
    assert.doesNotMatch(rendered, /Loading your idea|Try again/);
  }
});

test('a draft with no generated page shows its next move, changes and only its own experiment links', async () => {
  const href = '/v/ven_one/experiments?experiment_id=exp_latest';
  const data = {page:null, history:[
    {id:'new', current:true, confirmed:false, source:'Your draft', summary:'Invoice recovery', changes:['Changed the buyer'], reason:'Two finance leads asked', evidence:[{text:'Buyer interviews', href}]},
    {id:'old', current:false, source:'Original idea', summary:'Collections dashboard', changes:[], evidence:[{text:'Out of scope', href:'/v/ven_two/experiments?experiment_id=exp_other'}]}],
    market_plan:{state:'explore', plan:'Test a fixed fee', next:'Invite three buyers', why:'No invoices paid yet', evidence:[{text:'Pricing test',href}]}};
  const view = screen(path => ({ok:true,data:path.endsWith('/idea-page') ? data : {name:'Fintech'}}));
  view.render(); await flush();
  const tree = view.render(), rendered = JSON.stringify(tree);
  for (const phrase of ['Invoice recovery','Changed the buyer','Two finance leads asked','Collections dashboard','Original idea','Test a fixed fee','Invite three buyers','No invoices paid yet']) assert.ok(rendered.includes(phrase), phrase);
  assert.doesNotMatch(rendered, /no saved idea summary|Confirmed/);
  assert.ok(rendered.indexOf('Invoice recovery') < rendered.indexOf('Invite three buyers'));
  assert.ok(rendered.indexOf('Invite three buyers') < rendered.indexOf('Collections dashboard'));
  const links = nodes(tree).filter(n => n.type === 'a');
  assert.deepEqual(links.map(n => n.props.href), ['/v/ven_one/idea', href, href]);
  assert.equal(links[0].props['data-chat-route-native'], true);
});

test('focus reads newer changes, suppresses slow replies and retires content on owner and venture changes', async () => {
  let sequence = 0, late;
  const view = screen(path => {
    if (!path.endsWith('/idea-page')) return {ok:true,data:{name:'Company'}};
    const result = {ok:true,data:{page:{summary:'Version '+ ++sequence}}};
    return sequence === 2 ? new Promise(resolve => {late = () => resolve(result);}) : result;
  });
  view.render(); await flush();
  assert.match(JSON.stringify(view.render()), /Version 1/);
  view.focus(); view.render(); await flush();
  view.focus(); view.render(); await flush();
  late(); await flush();
  assert.match(JSON.stringify(view.render()), /Version 3/);
  view.switchOwner(); assert.doesNotMatch(JSON.stringify(view.render()), /Version 3/);
  await flush(); assert.match(JSON.stringify(view.render()), /Version 4/);
  view.switchVenture(); assert.doesNotMatch(JSON.stringify(view.render()), /Version 4/);
  await flush(); assert.match(JSON.stringify(view.render()), /Version 5/);
});

test('a market plan with neither a saved page nor a confirmed idea is still visible', async () => {
  const view = screen(path => ({ok:true,data:path.endsWith('/idea-page') ? {
    page:null, history:[], market_plan:{state:'hold', plan:'Confirm the buyer', next:'Review invoices', why:'No proof of purchase'}
  } : {name:'Checkout'}}));
  view.render(); await flush();
  const tree = JSON.stringify(view.render());
  assert.match(tree, /Open Idea and describe/);
  assert.match(tree, /Review invoices/);
  assert.doesNotMatch(tree, /How the idea changed|Try again|Confirmed/);
});

test('the local report provides the draft and evidence in one read without a separate session lookup', async () => {
  const href = '/v/ven_one/experiments?experiment_id=Paid%20audit';
  const data = {page:{summary:'Chargeback audits', customers:{current:['Law firms']}, offer:'Paid audit', goal:'Win a pilot'},
    history:[{id:'rev', current:true, confirmed:false, summary:'Chargeback audits', source:'Draft', changes:[], evidence:[]}],
    market_plan:{state:'continue', plan:'Repeat the test', evidence:[{text:'Booked pilots', href}]}};
  const view = screen(path => ({ok:true, data:path.endsWith('/idea-page') ? data : {name:'Acme'}}));
  view.render(); await flush();
  const tree = view.render();
  assert.equal(view.requests.length, 2);
  const copy = JSON.stringify(tree);
  for (const value of ['Law firms', 'Paid audit', 'Win a pilot']) assert.ok(copy.includes(value));
  assert.doesNotMatch(copy, /No experiment results yet|Tell Charlie the customers|Tell Charlie the offer/);
  assert.ok(nodes(tree).some(n => n.type === 'a' && n.props.href === href));
});
