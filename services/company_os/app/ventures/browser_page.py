"""Render generated source in an opaque frame, separate from the trusted save controls."""
import html
import json
import re

PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'self'; frame-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'">
<script>const snapshot = null /* local snapshot */;</script>
<title>__TITLE__</title>
<style>
body{margin:0;height:100dvh;display:flex;flex-direction:column}
header{font:13px/20px system-ui;color:#465465;background:#f7f8fa;border-bottom:1px solid #ddd;display:flex;align-items:center;padding:7px 16px;gap:14px;flex-wrap:wrap}
button{font:inherit;cursor:pointer;background:white;color:inherit;border:1px solid #ccd2d8;border-radius:5px;padding:2px 9px}
iframe{display:block;width:100%;flex:1;min-height:0;border:0}
#note{margin-right:auto}#note[data-error]{color:#aa2116}
</style>
<body><header><span id="note" role="status"></span><button id="copy" disabled>Back up data</button>
<button id="restore">Import data</button><input id="file" type="file" accept=".json" hidden></header>
<iframe sandbox="allow-scripts allow-downloads allow-forms" title="App"></iframe>
<script>
const frame = document.querySelector("iframe");
const note = document.getElementById("note"), copy = document.getElementById("copy");
const file = document.getElementById("file"), restore = document.getElementById("restore");
const storageKey = "__KEY__";
const place = snapshot ? "on this computer" : "in this browser";
let latest = null, version = 0, blocked = false;
function problem(text) {
  note.textContent = text;
  note.dataset.error = "";
}
function display(text) {
  note.textContent = text;
  delete note.dataset.error;
}
function mount(data) {
  const json = JSON.stringify(data).replaceAll("<","\\u003c");
  frame.srcdoc = __HEAD__ + "window.project={state:" + json +
    ",save(data){this.state=data;parent.postMessage({save:JSON.stringify(data)},'*')}};<\/script>" + __BODY__;
}
try {
  const stored = snapshot || JSON.parse(localStorage.getItem(storageKey) || "null");
  latest = stored?.data ?? null;
  version = stored?.version || 0;
  display(version ? "Restored " + place : "Private preview · App data stays " + place);
} catch {
  blocked = true;
  problem("Storage unavailable. Back up your data before closing.");
}
copy.disabled = latest === null;
mount(latest);
async function persist(json) {
  if (new Blob([json]).size > 1000000) return problem("Over 1 MB. Back up your data and reduce its size.");
  try {
    let conflict;
    if (snapshot) {
      const response = await fetch(location.pathname, {method:"POST", redirect:"error",
        headers:{"Content-Type":"application/json","If-Match":String(version)}, body:json});
      conflict = response.status === 409;
      if (!response.ok && !conflict) throw Error();
    } else {
      conflict = (JSON.parse(localStorage.getItem(storageKey) || "null")?.version || 0) !== version;
      if (!conflict) localStorage.setItem(storageKey, JSON.stringify({version:version+1,data:latest}));
    }
    if (conflict) {
      blocked = true;
      return problem("Another window saved first. Back up your changes, then reload.");
    }
    version++;
    return true;
  } catch {
    problem("Couldn’t save. Back up your data, then reopen the app.");
  }
}
// Each edit supplies the entire project. Keep only the newest while a write is in flight.
let pending = null;
async function save(json, importing = false) {
  try { latest = JSON.parse(json); }
  catch { return problem("Couldn’t save this data."); }
  copy.disabled = false;
  if (blocked) return;
  const idle = !pending;
  pending = {json, importing};
  if (!idle) return;
  display("Saving…");
  try {
    let sent;
    do {
      sent = pending;
      if (!await persist(sent.json)) return;
    } while (sent !== pending);
    if (sent.importing) mount(latest);
    display("Saved " + place);
  } finally {
    pending = null;
  }
}
addEventListener("message", event => {
  if (event.source === frame.contentWindow && typeof event.data?.save === "string") save(event.data.save);
});
copy.onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(latest)],{type:"application/json"}));
  a.download = "project-data.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
restore.onclick = () => file.click();
file.onchange = async () => {
  const input = file.files[0];
  file.value = "";
  if (!input || blocked) return;
  if (input.size > 1000000) return problem("Choose an app backup under 1 MB.");
  try {
    const json = JSON.stringify(JSON.parse(await input.text()));
    if (!version || confirm("Replace the data in this version with the selected backup?")) save(json, true);
  } catch { problem("Choose a JSON backup from this app."); }
};
</script></body></html>"""


def render(title: str, body: str, css: str, javascript: str, project_id: str) -> str:
    # Let form handlers run locally. CSP still prevents the browser from sending a form.
    head = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="connect-src \'none\'; frame-src \'none\'; form-action \'none\'">'
            f'<title>{html.escape(title)}</title><script>')
    content = f'<style>{css}</style><body>{body}<script>{javascript}</script></body>'

    def literal(value: str) -> str:
        return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")

    parts = {"__KEY__": "supymem:" + project_id, "__TITLE__": html.escape(title),
             "__HEAD__": literal(head), "__BODY__": literal(content)}
    return re.sub("|".join(parts), lambda match: parts[match[0]], PAGE)
