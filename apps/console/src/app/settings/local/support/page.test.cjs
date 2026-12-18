const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

test("support downloads are local, single-flight and report only confirmed saves", async () => {
  const code = ts.transpileModule(readFileSync(join(__dirname, "page.tsx"), "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  for (const mode of ["hosted", "saved", "failed", "retired", "oversized"]) {
    const exports = {}, saves = [], requests = [], states = [];
    const bundle = new Blob([JSON.stringify({ desktop_crashes: [{ process: "rust" }] })]);
    const build = (type, props) => ({ type, props });
    let unmount;
    vm.runInNewContext(code, {exports,
      fetch: async (path, init) => {
        requests.push([path, init.method]);
        return {ok:true, blob: async () => mode === "oversized" ? {size: 64 * 1024 ** 2 + 1} : bundle};
      },
      require: name => name === "react" ? {
        useState: initial => [initial, value => states.push(value)],
        useRef: current => ({current}), useEffect: fn => {unmount = fn();},
      } : name === "react/jsx-runtime" ? { jsx: build, jsxs: build } : {
        useLocalMode: () => mode !== "hosted", isInstalledExport: () => true, MAX_NATIVE_EXPORT_BYTES: 64 * 1024 ** 2,
        saveBlob: async (blob, filename, current) => {
          saves.push({blob, filename, current:current()}); return mode === "saved";
        },
      },
    });
    const tree = exports.default();
    assert.equal(requests.length, 0);
    if (mode === "hosted") { assert.equal(tree, null); continue; }
    const button = tree.props.children.find(node => node.type === "button");
    button.props.onClick(); button.props.onClick();
    if (mode === "retired") unmount();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(requests, [["/api/local/support-bundle", undefined]]);
    assert.deepEqual(saves, ["retired", "oversized"].includes(mode) ? [] : [{blob: bundle, filename: "supymem-support.json", current: true}]);
    const status = states.filter(value => typeof value === "string").at(-1);
    if (mode === "saved") assert.match(status, /Supymem Exports/);
    else if (mode === "failed") assert.match(status, /could not save/i);
    else if (mode === "oversized") assert.match(status, /64 MiB/);
    else assert.doesNotMatch(status, /saved|ready/i);
  }
});
