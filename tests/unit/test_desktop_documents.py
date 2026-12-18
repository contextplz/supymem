from types import SimpleNamespace
import json
import pytest

from tests.unit.chat.test_build_routing import venture


def test_local_desktop_document_opens_only_the_selected_venture_answer(venture, monkeypatch, tmp_path):
    from app.api import desktop_documents as desktop
    from app.chat.store import append_message
    from app.credits import metered

    client, vid, wid = venture
    endpoint = f"/ventures/{vid}/desktop-documents"
    monkeypatch.setenv("COMPANY_OS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "_mac", lambda: True)
    checked = []
    def launch(app, path):
        assert app == "Numbers" and path.suffix == ".csv"
        assert path.stat().st_mode & 0o077 == 0
        checked.append(path.read_text())
        return True

    monkeypatch.setattr(desktop, "open_document", launch)
    async def choose(messages, **options):
        from llm_gateway.routing import resolve_tier
        assert resolve_tier(options["purpose"]) == "pro"
        assert options["workspace_id"] == wid and options["venture_id"] == vid
        assert "Alpha" in messages[-1]["content"] and "Beta" not in messages[-1]["content"]
        result = {"app":"Numbers", "content":""}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])
    monkeypatch.setattr(metered, "llm", choose)
    saved = append_message(vid, role="assistant", body_md="Alpha\n```csv\nitem,amount\nA,12\nB,-3\n```", kind="text")
    other = append_message(vid, role="user", body_md="Beta", kind="text")
    for key in [other["id"], "unknown"]:
        assert client.post(endpoint, json={"message_id":key}).status_code == 404
    res = client.post(endpoint, json={"message_id":saved["id"]})
    assert res.status_code == 200, res.text[:260]
    assert res.json()["verified"] and checked == ["item,amount\nA,12\nB,-3\n"]
    assert client.post(endpoint, json={"message_id":saved["id"], "path":"file"}).status_code == 422
    assert client.post(endpoint, json={"message_id":saved["id"], "instruction":"Make a report in Pages"}).status_code == 422
    monkeypatch.setattr(desktop, "_mac", lambda: False)
    assert client.post(endpoint, json={"message_id":saved["id"]}).status_code == 409
    assert len(checked) == 1


@pytest.mark.parametrize("data", ["a,b\n1", "a,b\na,=1+1", "a,b\na, +CMD", 'a,b\n"unterminated', "a,b\n1,@hello", "a,b\na,-test"])
def test_desktop_sheet_rejects_malformed_or_active_cells(data):
    from tests.company_os_harness import load_company_os_app
    load_company_os_app()
    from app.api.desktop_documents import _sheet
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        _sheet(data)
