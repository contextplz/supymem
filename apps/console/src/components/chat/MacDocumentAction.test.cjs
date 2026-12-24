const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const code = ts.transpileModule(readFileSync(__dirname + "/MacDocumentAction.tsx", "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
}).outputText;

function setup({ platform = "MacIntel", desktop = true, maxTouchPoints = 0, ...props } = {}) {
  const exports = {}, hooks = [], calls = [], replies = [];
  let index;
  const react = {
    useState(value) {
      const key = index++;
      return [hooks[key] ??= value, next => { hooks[key] = next; }];
    },
    useRef(value) { return hooks[index++] ??= { current: value }; },
  };
  const modules = {
    react, "react/jsx-runtime": require("react/jsx-runtime"), "./ChatDock.module.css": { default: {} },
    "@/components/primitives/ErrorNotice": { ErrorNotice: "notice" },
    "@/lib/desktop": { isDesktopShell: () => desktop },
    "@/lib/client": { api(path, init) { calls.push([path, init.method, JSON.parse(init.body)]); return new Promise(resolve => replies.push(resolve)); } },
  };
  vm.runInNewContext(code, { exports, navigator: {platform, maxTouchPoints}, require: id => modules[id] });
  const flatten = node => node?.props ? [node, ...[node.props.children].flat().flatMap(flatten)] : [];
  const find = label => {
    index = 0;
    const tree = exports.MacDocumentAction({ ventureId: "ven/a", messageId: "msg_123", text: "Name,Next step\nAda,Call", disabled: false, ...props });
    return flatten(tree).find(node => node.type === label || node.props.children === label)?.props;
  };
  return { find, calls, finish: async value => { replies.shift()(value); await new Promise(setImmediate); } };
}

test("only saved substantial replies and CSV in the installed Mac app have a document action", () => {
  const dock = readFileSync(__dirname + "/ChatDock.tsx", "utf8");
  assert.match(dock, /local && ventureId && role === "assistant" && m.id !== streaming\?\.messageId && !isQuestionReply\(m\) &&\s*<MacDocumentAction key=\{scope.current\}/);
  for (const settings of [{platform: "Win32"}, {platform: "Linux"}, {maxTouchPoints: 5}, {desktop: false},
    {messageId: "local-err-1"}, {text: "Got it."}, {text: "a".repeat(32001)}]) {
    assert.equal(setup(settings).find("Use on Mac"), undefined);
  }
  assert.ok(setup({text: "A detailed customer interview brief. ".repeat(8)}).find("Use on Mac"));
});

test("one click sends only the saved message ID and optional instruction, and reports the real outcome", async () => {
  for (const instruction of ["", "Turn this into a brief in Pages"]) {
    const { find, calls, finish } = setup();
    find("Use on Mac").onClick();
    assert.equal(find("textarea").maxLength, 1500);
    find("textarea").onChange({target: {value: "  " + instruction + "  "}});
    assert.equal(calls.length, 0);
    const submit = find("form").onSubmit;
    submit({preventDefault() {}});
    submit({preventDefault() {}});
    assert.equal(find("Preparing document…").disabled, true);
    assert.match(find("p").children, /macOS.*Automation/);
    assert.deepEqual(calls, [["/api/ventures/ven%2Fa/desktop-documents", "POST", {message_id: "msg_123", instruction}]]);
    const message = instruction ? "Check the document in Pages." : "Opened and checked the draft in Numbers.";
    await finish({ok: true, data: {message, verified: !instruction}});
    assert.equal(find("p").children, message);
    assert.equal(find("form"), undefined);
  }
});

test("errors preserve the instruction and never retry automatically", async () => {
  const { find, calls, finish } = setup();
  find("Use on Mac").onClick();
  find("textarea").onChange({target: {value: "Make a tracker"}});
  find("form").onSubmit({preventDefault() {}});
  await finish({ok: false, data: {detail: "Open an active venture with your own model."}});
  assert.equal(find("notice").error, "Open an active venture with your own model.");
  assert.equal(find("textarea").value, "Make a tracker");
  assert.equal(find("Create document").disabled, false);
  assert.equal(calls.length, 1);
});

test("revise a copy uses the latest generated text, requires instructions and survives a failed revision", async () => {
  const { find, calls, finish } = setup();
  const submit = () => find("form").onSubmit({preventDefault() {}});
  const first = { app: "TextEdit", content: "First note" };
  const next = { ...first, content: "Revised note" };
  find("Use on Mac").onClick();
  submit();
  await finish({ok: true, data: {message: "Created", draft: first}});
  find("Revise a copy").onClick();
  assert.equal(find("Create revised copy").disabled, true);
  submit();
  assert.equal(calls.length, 1);
  find("textarea").onChange({target:{value:"Shorten"}});
  submit();
  assert.deepEqual(calls[1][2], {message_id: "msg_123", instruction: "Shorten", previous: first});
  await finish({ok:false, data:{detail:"Try again"}});
  assert.equal(find("textarea").value, "Shorten");
  submit();
  await finish({ok:true, data:{message:"Checked", draft: next}});
  find("Revise a copy").onClick();
  assert.equal(find("textarea").value, "");
  find("Cancel").onClick();
  find("Revise a copy").onClick();
  find("textarea").onChange({target:{value:"Translate"}});
  submit();
  assert.deepEqual(calls[3][2].previous, next);
});
