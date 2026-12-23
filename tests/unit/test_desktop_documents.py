from types import SimpleNamespace
import json
import pytest

from tests.unit.chat.test_build_routing import venture as venture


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


def test_revise_a_copy_uses_the_last_generated_sheet_and_keeps_both_files(venture, monkeypatch, tmp_path):
    from app.api import desktop_documents as desktop
    from app.chat.store import append_message

    client, vid, _ = venture
    endpoint = f"/ventures/{vid}/desktop-documents"
    monkeypatch.setenv("COMPANY_OS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "_mac", lambda: True)
    opened, calls = [], []
    def launch(app, path):
        assert app == "Numbers"
        opened.append(path)
        return True

    async def model(messages, **_):
        calls.append(json.loads(messages[-1]["content"]))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(output)))])

    monkeypatch.setattr(desktop, "open_document", launch)
    monkeypatch.setattr(desktop.metered, "llm", model)
    saved = append_message(vid, role="assistant", body_md="Audit\n```csv\nitem,amount\nA,12\nB,5\n```", kind="text")
    base = {"message_id": saved["id"]}
    output = {"app": "Numbers", "content": ""}
    first = client.post(endpoint, json=base).json()
    opened[0].write_text("private changes on Mac")
    edit = {**base, "previous": first["draft"], "instruction": "Keep only B."}
    assert client.post(endpoint, json={**edit, "instruction": " "}).status_code == 422
    assert calls == []  # No model call to copy a ready-to-use CSV.
    for bad in ["", "item,amount\nA,12\nB,5", "item,amount\nB,=5"]:
        output["content"] = bad
        assert client.post(endpoint, json=edit).status_code == 422
    assert len(opened) == 1
    output["content"] = "item,amount\nB,5"
    second = client.post(endpoint, json=edit).json()
    assert calls[-1]["previous"] == {"app": "Numbers", "content": "item,amount\nA,12\nB,5\n"}
    assert "private changes" not in json.dumps(calls)
    assert second["verified"] and second["draft"]["content"] == opened[1].read_text() == "item,amount\nB,5\n"
    assert opened[0] != opened[1] and opened[0].read_text() == "private changes on Mac"
    output["app"] = "Pages"
    output["content"] = "new text"
    assert client.post(endpoint, json={**edit, "previous": second["draft"]}).status_code == 422
    assert len(opened) == 2
    monkeypatch.setattr(desktop, "open_document", lambda app, path: False)
    output["app"] = "TextEdit"
    held = client.post(endpoint, json={**base, "instruction": "Open in TextEdit"}).json()
    assert held["verified"] is False
    assert held["filename"] in held["message"] and "TextEdit" in held["message"] and "Automation" in held["message"]
    assert (tmp_path / "Desktop drafts" / held["filename"]).read_text() == "new text"
