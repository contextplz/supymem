import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

from tests.unit.chat.test_build_routing import venture


def test_local_founder_can_build_reopen_and_export_without_a_coding_subscription(venture, monkeypatch):
    from app.credits import metered

    client, vid, wid = venture
    base = f"/ventures/{vid}/model-apps"
    calls = []
    async def model(messages, **options):
        assert options["purpose"] == "build.model" and options["workspace_id"] == wid
        calls.append(messages)
        source = {"title": "Invoice check", "html": '<input id="n"><button id="run">Calculate</button><output id="result"></output>',
                  "css": "button {color: blue}", "javascript": 'document.querySelector("#run").onclick=()=>{document.querySelector("#result").value=Number(document.querySelector("#n").value)*2}'}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(source)))])
    monkeypatch.setattr(metered, "llm", model)
    assert client.get(base).json() == []
    assert client.post(base, json={"prompt": " "}).status_code == 422
    result = client.post(base, json={"prompt": "Build an invoice calculator."})
    assert result.status_code == 200, result.text[:300]
    assert client.get(base).json() == [result.json()]
    path = base + "/" + result.json()["id"] + ".zip"
    assert client.get(path.replace(vid, "missing")).status_code == 404
    with ZipFile(io.BytesIO(client.get(path).content)) as bundle:
        assert sorted(bundle.namelist()) == ["README.txt", "index.html"]
        assert b"Calculate" in bundle.read("index.html")
        assert b"Cloudflare Pages" in bundle.read("README.txt")
    assert len(calls) == 1


def test_local_chat_uses_founder_model_when_no_tool_is_connected(venture, monkeypatch):
    from app.credits import metered
    from desktop_runtime import agent_status
    client, vid, _ = venture
    monkeypatch.setattr(agent_status, "statuses", lambda **kwargs: [])
    async def model(messages, **opts):
        assert opts["purpose"] == "build.model"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(
            {"title": "Invoice check", "html": "<button>Calculate</button>", "css": "", "javascript": "let n=1;"})))])
    monkeypatch.setattr(metered, "llm", model)
    reply = client.post(f"/ventures/{vid}/chat", json={"message": "Build an app to check invoices for duplicate charges."})
    assert reply.status_code == 200, reply.text[:180]
    assert client.get(f"/ventures/{vid}/model-apps").json(), reply.text[:300]


def test_local_export_runs_offline_in_chrome(tmp_path):
    from pathlib import Path
    import pytest
    from tests.company_os_harness import load_company_os_app
    load_company_os_app()
    from desktop_runtime.cu_browser.chrome import CHROME_BIN
    from app.api.model_apps import Source, _document
    if not Path(CHROME_BIN).exists():
        pytest.skip("Requires Google Chrome for Mac")
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    app = Source(title="Hours × cost", html='<input type="number"><button>Calculate</button><output></output><a download="result.csv">Export</a>',
        css="", javascript="""document.querySelector('button').onclick = () => {
          document.querySelector('output').textContent = Number(document.querySelector('input').value)*25;
        }
        document.querySelector('a').href = URL.createObjectURL(new Blob(['total\\n100'], {type:'text/csv'}));""")
    path = tmp_path / "index.html"
    path.write_text(_document(app))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", chromium_sandbox=True)
        page = browser.new_page(offline=True)
        page.goto(path.as_uri())
        frame = page.frame_locator("iframe")
        frame.locator("input").fill("4")
        frame.get_by_role("button").click(timeout=3000)
        assert frame.locator("output").text_content() == "100"
        with page.expect_download(timeout=3000) as event:
            frame.get_by_text("Export").click()
        assert event.value.suggested_filename == "result.csv"
        assert event.value.path().read_text() == "total\n100"
        browser.close()


def test_unconfigured_model_in_chat_shows_setup_without_starting_build(venture, monkeypatch):
    from app.credits import metered
    from app.credits.errors import CreditsUnavailable
    from desktop_runtime import agent_status

    client, vid, _ = venture
    monkeypatch.setattr(agent_status, "statuses", lambda **kwargs: [])

    async def missing(*args, **kwargs):
        raise CreditsUnavailable()

    monkeypatch.setattr(metered, "llm", missing)
    reply = client.post(f"/ventures/{vid}/chat", json={"message": "Build an app to check invoices for duplicate charges."})
    assert reply.status_code == 200 and "Keys and connections" in reply.text
    assert client.get(f"/ventures/{vid}/model-apps").json() == []
