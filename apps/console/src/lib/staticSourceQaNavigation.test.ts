import assert from "node:assert/strict";
import test from "node:test";
import fs from "node:fs";
import vm from "node:vm";
import ts from "typescript";
import { revisionBuildHref } from "./siteRevision.ts";

const orderSource = fs.readFileSync(new URL("../app/v/[ventureId]/device-work-orders/[orderId]/page.tsx", import.meta.url), "utf8");
const siteSource = fs.readFileSync(new URL("../app/v/[ventureId]/site/page.tsx", import.meta.url), "utf8");

function renderedQaHref(runId: string): string {
  const tree = ts.createSourceFile("order.tsx", orderSource, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  let paragraph = "";
  function visit(node: ts.Node) {
    if (ts.isJsxElement(node) && node.getText(tree).startsWith("<p>Saved QA run:")) paragraph = node.getText(tree);
    ts.forEachChild(node, visit);
  }
  visit(tree); assert.ok(paragraph);
  let href = "";
  const context = vm.createContext({
    qaRun: { app_id: "app_owned", id: runId }, ventureId: "ven_owned", revisionBuildHref, Link: "owned-link",
    React: { createElement(type: unknown, props: { href?: string } | null) {
      if (type === "owned-link") href = props?.href || "";
      return null;
    } },
  });
  vm.runInContext(ts.transpileModule(`(${paragraph});`, { compilerOptions: {
    target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React,
  } }).outputText, context);
  assert.ok(href); return href;
}

async function actualBuildSelection(href: string) {
  const tree = ts.createSourceFile("site.tsx", siteSource, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  let body = "";
  function visit(node: ts.Node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === "buildAwaitingReview") body = node.getText(tree);
    ts.forEachChild(node, visit);
  }
  visit(tree); assert.ok(body);
  const page = new URL(href, "http://localhost");
  assert.equal(page.pathname, "/v/ven_owned/site");
  assert.equal(page.searchParams.get("app"), "app_owned");
  const items = ["bsi_newer", "bsi_older"].map(id => ({
    id, app_id: "app_owned", artifact_profile: "static_landing_v1", runtime_version: 1,
  }));
  const context = vm.createContext({
    URLSearchParams, window: { location: page },
    websiteApi: async (_scope: unknown, path: string) => {
      if (path === "/api/ventures/ven_owned/apps") return {ok: true, data: {items: [{id: "app_owned"}]}};
      if (path === "/api/apps/app_owned/builds") return {ok: true, data: {items}};
      assert.equal(path, "/api/builds/bsi_older");
      return {ok: true, data: items[1]};
    },
  });
  vm.runInContext(ts.transpileModule(body + ";globalThis.read=buildAwaitingReview;", {
    compilerOptions: { target: ts.ScriptTarget.ES2022 },
  }).outputText, context);
  return context.read("ven_owned", {});
}

test("saved-source QA links select the exact private site revision and never substitute another run", async () => {
  assert.equal((await actualBuildSelection(renderedQaHref("bsi_older"))).id, "bsi_older");
  assert.equal(await actualBuildSelection(renderedQaHref("bsi_missing")), null);
});
