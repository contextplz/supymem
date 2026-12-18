import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";
import { isBetaHiddenPath } from "./betaRoutes.ts";
import * as guide from "./capabilityGuide.ts";

type Node = { type: unknown; props: Record<string, any> };
const nodes = (value: any): Node[] => Array.isArray(value) ? value.flatMap(nodes)
  : value?.props ? [value, ...nodes(value.props.children)] : [];
const text = (value: any): string => Array.isArray(value) ? value.map(text).join(" ")
  : value?.props ? text(value.props.children) : typeof value === "string" || typeof value === "number" ? String(value) : "";

function view(ventureId?: string, clipboardFails = false, motion: Record<string, unknown> = {}) {
  const states: any[] = [], copied: string[] = [], prefills: string[] = [], effects: (() => any)[] = [];
  let cursor = 0;
  const jsx = (type: any, props: any): any => typeof type === "function" ? type(props) : ({ type, props });
  const exports: Record<string, any> = {};
  const source = readFileSync(new URL("../components/guide/CapabilityGuide.tsx", import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  vm.runInNewContext(code, {
    ...motion,
    exports, navigator: { clipboard: { async writeText(value: string) {
      if (clipboardFails) throw new Error("Clipboard unavailable");
      copied.push(value);
    } } },
    require(id: string) {
    if (id === "@/components/chat/ChatLink") return { default: "a", ChatAnchor: "a", captureChatLink() {} };

      if (id === "react") return { useRef: () => ({ current: null }), useEffect: (effect: () => any) => effects.push(effect), useState(initial: any) {
        const index = cursor++;
        if (!(index in states)) states[index] = initial?.state === "loading"
          ? { state: "ready", items: guide.GUIDE_CAPABILITIES.flatMap(card => (card.requires || []).map(name => ({ name, state: "ready" }))) }
          : initial;
        return [states[index], (value: any) => { states[index] = value; }];
      } };
      if (id === "react/jsx-runtime") return { jsx, jsxs: jsx };
      if (id === "next/link") return { default: "a" };
      if (id === "@/lib/capabilityGuide") return guide;
      if (id === "@/lib/chatPrefill") return { prefillChat: (prompt: string) => prefills.push(prompt) };
      if (id === "@/components/layout/LocalModeBoundary") return { useFeatureVisibility: () => () => true };
      if (id === "@/lib/client") return { api() { throw new Error("Unexpected capability fetch"); } };
      if (id.endsWith("/capabilities/capabilities")) return { capabilityView: (value: unknown) => value };
      if (id === "@/components/layout/AppShell") return { AppShell: "shell" };
      if (id === "@/components/layout/NavIcons") return { NAV_ICONS: new Proxy({}, { get: () => () => jsx("svg", {}) }) };
      if (id.endsWith(".module.css")) return { default: new Proxy({}, { get: (_, key) => key }) };
      throw new Error(`Unexpected guide dependency: ${id}`);
    },
  });
  return { copied, prefills, effects, render() { cursor = 0; effects.length = 0; return exports.CapabilityGuide({ ventureId }); } };
}

test("the desktop start guide offers a draft and allows deferred answers", () => {
  const start = guide.GUIDE_CAPABILITIES.find(card => card.id === "clarify")!;
  assert.match(start.result, /continue with what you shared/);
  assert.equal(start.destination, "new");
  assert.equal(guide.guidePromptById("clarify"), start.prompt);
  for (const id of [null, "", "not-a-guide-prompt", "clarify&send=1", "publish"])
    assert.equal(guide.guidePromptById(id), undefined);
});

test("guide filters combine case-insensitive words, topics and stages, with an honest empty result", () => {
  assert.ok(guide.filterGuideCapabilities("  PRIVATE   pilot  ", "All topics", "Any stage").some(card => card.id === "pilot"));
  assert.ok(guide.filterGuideCapabilities("morning", "Work & memory", "Customers").some(card => card.id === "routines"));
  assert.deepEqual(guide.filterGuideCapabilities("morning", "Website", "Customers"), []);
  assert.deepEqual(guide.filterGuideCapabilities("choose a first offer", "Start & shape", "Customers"), []);
  assert.deepEqual(guide.filterGuideCapabilities("not-a-capability-xyz", "All topics", "Any stage"), []);
});

test("the actual global guide page preserves one valid selected venture and safely keeps portfolio fallbacks", async () => {
  const exports: Record<string, any> = {};
  const source = readFileSync(new URL("../app/guide/page.tsx", import.meta.url), "utf8");
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  } }).outputText;
  vm.runInNewContext(code, { exports, require(id: string) {
    if (id === "@/components/chat/ChatLink") return { default: "a", ChatAnchor: "a", captureChatLink() {} };

    if (id === "react/jsx-runtime") return { jsx: (type: any, props: any) => ({ type, props }) };
    if (id === "@/components/guide/CapabilityGuide") return { GuidePage: "guide-page" };
    throw new Error(`Unexpected guide route dependency: ${id}`);
  } });
  for (const raw of ["ven_fixture", "  ven_fixture  "]) {
    const route = await exports.default({ searchParams: Promise.resolve({ venture: raw }) });
    assert.equal(route.props.ventureId, "ven_fixture");
    const tree = nodes(view(route.props.ventureId).render());
    assert.equal(tree.find(node => node.props["data-usage-control"] === "guide_open" && node.props.href === "/v/ven_fixture")?.props.href, "/v/ven_fixture");
    assert.ok(tree.some(node => node.props["data-usage-control"] === "guide_open" && node.props.href === "/v/ven_fixture/research"));
    assert.ok(tree.some(node => node.props["data-usage-control"] === "guide_open" && node.props.href === "/v/ven_fixture/site"));
  }
  for (const raw of [undefined, "", " ", ["ven_fixture"], ["ven_fixture", "ven_other"], "other", "ven_", "ven_x/../../other", "ven_x?send=1", "ven_x%2Fother", "ven_x\u0000", `ven_${"x".repeat(125)}`]) {
    const route = await exports.default({ searchParams: Promise.resolve({ venture: raw }) });
    assert.equal(route.props.ventureId, undefined, JSON.stringify(raw));
    const tree = nodes(view(route.props.ventureId).render());
    assert.equal(tree.find(node => node.props.className === "primary")?.props.href, "/new");
    assert.equal(guide.guideDestinationHref("research", route.props.ventureId), "/");
    assert.equal(guide.guideDestinationHref("site", route.props.ventureId), "/");
  }
  const withUnrelated = await exports.default({ searchParams: Promise.resolve({ venture: "ven_fixture", start: "1", workspace: "ws_other" }) });
  assert.deepEqual(Object.keys(withUnrelated.props), ["ventureId"]);
  assert.equal(withUnrelated.props.ventureId, "ven_fixture");
  assert.equal((await exports.default({ searchParams: Promise.resolve({ unrelated: "ven_other" }) })).props.ventureId, undefined);
  assert.equal((await exports.default({})).props.ventureId, undefined);
});

test("guide destinations point to mounted screens and retain venture context without starting work", () => {
  const hrefFor = guide.guideDestinationHref;
  const expected = {
    new: "/new?guide_prompt=clarify", overview: "/v/ven_fixture", idea: "/v/ven_fixture/idea/current", research: "/v/ven_fixture/research",
    site: "/v/ven_fixture/site", gtm: "/gtm?venture=ven_fixture", leads: "/v/ven_fixture/leads", experiments: "/v/ven_fixture/experiments",
    "market-map": "/v/ven_fixture/market-map", settings: "/settings/local", builds: "/v/ven_fixture/builds",
    connections: "/connections?venture=ven_fixture", "coding-tools": "/settings/local#coding-tools",
    "local-models": "/settings/local#providers-title", data: "/settings/local#your-data-title",
  } satisfies Record<guide.GuideDestination, string>;
  for (const [destination, href] of Object.entries(expected)) {
    assert.equal(hrefFor(destination as guide.GuideDestination, "ven_fixture"), href);
    const route = href.split(/[?#]/)[0].replace("/v/ven_fixture", "/v/[ventureId]");
    assert.ok(existsSync(new URL(`../app${route === "/" ? "" : route}/page.tsx`, import.meta.url)), `${destination} has a mounted page`);
    assert.equal(isBetaHiddenPath(href), false, `${destination} is reachable in beta`);
    assert.equal(isBetaHiddenPath(hrefFor(destination as guide.GuideDestination)), false, `${destination} fallback is reachable in beta`);
    assert.doesNotMatch(href, /[?&](?:build|start|send|approve|skip_page)=/);
  }
  for (const card of guide.GUIDE_CAPABILITIES) {
    assert.ok(card.destination in expected, `${card.id} uses a verified destination`);
    for (const ventureId of ["ven_fixture", undefined])
      assert.equal(isBetaHiddenPath(hrefFor(card.destination, ventureId)), false, `${card.id} cannot link to a hidden beta route`);
  }
  for (const destination of ["overview", "idea", "research", "site", "leads", "experiments", "market-map", "builds"] as const)
    assert.equal(hrefFor(destination), "/", `${destination} asks for a venture first`);
  assert.equal(hrefFor("new"), expected.new);
  for (const destination of ["gtm", "connections"] as const)
    assert.equal(hrefFor(destination), `/${destination}`);
  assert.equal(hrefFor("settings"), "/settings/local");
  assert.equal(hrefFor("research", "venture /?"), "/v/venture%20%2F%3F/research");
  assert.equal(hrefFor("gtm", "venture /?"), "/gtm?venture=venture%20%2F%3F");
});

test("actual guide exposes labeled controls, status, one primary action and working filter reset", () => {
  const h = view(), tree = nodes(h.render());
  assert.equal(new Set(guide.GUIDE_CAPABILITIES.map(card => card.id)).size, guide.GUIDE_CAPABILITIES.length, "card headings have unique ids");
  assert.equal(tree.filter(node => node.type === "h1").length, 1);
  assert.equal(tree.filter(node => node.props.className === "primary").length, 1);
  assert.equal(tree.find(node => node.props.className === "primary")?.props.href, "/new");
  assert.ok(tree.some(node => node.type === "label" && text(node).includes("Search capabilities and examples") && nodes(node).some(child => child.type === "input")));
  assert.ok(tree.some(node => node.type === "label" && text(node).includes("I am at") && nodes(node).some(child => child.type === "select")));
  assert.ok(tree.some(node => node.props.role === "group" && node.props["aria-label"] === "Filter by topic"));
  assert.ok(tree.some(node => node.props.role === "status" && node.props["aria-live"] === "polite"));
  assert.ok(tree.some(node => node.props.href === "#guide-explore"));
  assert.ok(tree.some(node => node.props.id === "guide-explore" && node.props.tabIndex === -1));
  assert.doesNotMatch(text(h.render()), /—|GPT-6\.1|ven_fixture|error_code|insufficient_credits/);
  for (const button of tree.filter(node => node.type === "button")) assert.equal(button.props.type, "button");
  for (const article of tree.filter(node => node.type === "article" && node.props["aria-labelledby"]))
    assert.ok(nodes(article).some(node => node.type === "h3" && node.props.id === article.props["aria-labelledby"]));
  const fallbacks = tree.filter(node => node.props["data-usage-control"] === "guide_open" && node.props.href === "/");
  assert.ok(fallbacks.length);
  for (const link of fallbacks) assert.match(text(link), /Choose a venture/);
  tree.find(node => node.type === "input")!.props.onChange({ target: { value: "not-a-capability-xyz" } });
  const empty = h.render();
  assert.match(text(empty), /No matches yet/);
  nodes(empty).find(node => node.type === "button" && text(node) === "Clear filters")!.props.onClick();
  assert.equal(nodes(h.render()).filter(node => node.props["data-usage-control"] === "guide_open").length, guide.GUIDE_CAPABILITIES.length);
  nodes(h.render()).find(node => node.type === "select")!.props.onChange({ target: { value: "Customers" } });
  assert.equal(nodes(h.render()).find(node => node.type === "select")?.props.value, "Customers");
  assert.equal(nodes(h.render()).filter(node => node.props["data-usage-control"] === "guide_open").length,
    guide.filterGuideCapabilities("", "All topics", "Customers").length);
  nodes(h.render()).find(node => node.type === "button" && text(node) === "Research")!.props.onClick();
  const filtered = nodes(h.render());
  assert.equal(filtered.find(node => node.type === "button" && text(node) === "Research")?.props["aria-pressed"], true);
  assert.equal(filtered.filter(node => node.type === "article").length, guide.filterGuideCapabilities("", "Research", "Customers").length);
});

test("copying a usable example only writes its words, reports success and handles denied clipboard", async () => {
  for (const fails of [false, true]) {
    const h = view("ven_fixture", fails), tree = nodes(h.render());
    const card = guide.GUIDE_CAPABILITIES.find(card => card.prompt)!;
    const copy = tree.find(node => node.props["aria-label"] === `Copy example for ${card.title}`);
    assert.ok(copy);
    copy.props.onClick();
    await new Promise(setImmediate);
    assert.deepEqual(h.copied, fails ? [] : [card.prompt]);
    assert.match(text(h.render()), fails ? /copy it manually/ : /Copied\. Adapt it in your conversation\./);
  }
});

test("the guide renders ordered sections, all native FAQs and exact prompts that prefill without sending", () => {
  const renderedGuide = view("ven_fixture"), tree = nodes(renderedGuide.render());
  assert.equal(text(tree.find(node => node.type === "h1")), "How to use Supymem");
  assert.deepEqual(tree.filter(node => node.type === "h2").map(text), ["Is this worth building?", "Explore your next step", "FAQs"]);
  const sections = tree.filter(node => node.type === "nav" && node.props["aria-label"] === "Guide sections");
  for (const link of nodes(sections).filter(node => node.type === "a")) assert.ok(tree.some(node => `#${node.props.id}` === link.props.href));
  const faqs = tree.filter(node => node.props["data-usage-control"] === "guide_faq");
  assert.ok(faqs.length > 0);
  assert.equal(faqs.length, guide.GUIDE_FAQS.length);
  guide.GUIDE_FAQS.forEach((faq, index) => {
    assert.equal(faqs[index].type, "details");
    assert.ok(nodes(faqs[index]).some(node => node.type === "summary" && text(node).includes(faq.question)));
    assert.ok(text(faqs[index]).includes(faq.answer));
  });
  assert.match(text(faqs), /do not contact anyone/);
  const images = tree.filter(node => node.type === "img");
  assert.ok(images.some(node => node.props.src === "/charlie/charlie-mark.png" && node.props.alt));
  for (const image of images) {
    assert.match(image.props.src, /^\/charlie\//);
    assert.ok(existsSync(new URL("../../public" + image.props.src, import.meta.url)), image.props.src);
  }
  const prompts = guide.GUIDE_CAPABILITIES.filter(card => card.prompt);
  tree.filter(node => node.props["data-guide-prompt"]).forEach((node, index) => {
    assert.equal(node.type, "button");
    node.props.onClick();
    assert.equal(renderedGuide.prefills[index], prompts[index].prompt);
  });
  assert.equal(renderedGuide.prefills.length, prompts.length);
  const global = nodes(view().render()).filter(node => node.props["data-guide-prompt"]);
  assert.equal(global.length, 0, "Venture prompts need an open venture");
});

test("scroll reveals clean up safely and reduced motion disables all animation and transitions", () => {
  let callback: any, disconnected = 0;
  const observed: any[] = [], unobserved: any[] = [];
  const element = { dataset: { guideReveal: "ready" } };
  class Observer {
    constructor(onEntries: any) { callback = onEntries; }
    observe(target: any) { observed.push(target); }
    unobserve(target: any) { unobserved.push(target); }
    disconnect() { disconnected++; }
  }
  for (const reduced of [true, false]) {
    const renderedGuide = view("ven_fixture", false, { IntersectionObserver: Observer, window: { matchMedia: () => ({ matches: reduced }) } });
    renderedGuide.render().props.ref.current = { querySelectorAll: () => [element] };
    const cleanup = renderedGuide.effects.at(-1)!();
    if (reduced) { assert.equal(cleanup, undefined); assert.equal(observed.length, 0); }
    else {
      assert.equal(element.dataset.guideReveal, "pending");
      assert.deepEqual(observed, [element]);
      callback([{ target: element, isIntersecting: false }]);
      assert.equal(element.dataset.guideReveal, "pending");
      callback([{ target: element, isIntersecting: true }]);
      assert.equal(element.dataset.guideReveal, "visible");
      assert.deepEqual(unobserved, [element]);
      cleanup(); assert.equal(disconnected, 1);
    }
  }
  const css = readFileSync(new URL("../components/guide/CapabilityGuide.module.css", import.meta.url), "utf8");
  const reduced = css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"));
  for (const property of ["animation", "transition", "transform"]) assert.match(reduced, new RegExp(`${property}: none !important`));
  assert.match(reduced, /opacity: 1 !important/);
  assert.doesNotMatch(css, /prefers-color-scheme|data-theme/);
});
