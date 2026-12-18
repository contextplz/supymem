from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess, TimeoutExpired
from unittest.mock import patch

import pytest

from desktop_runtime.venture_documents import open_document


@pytest.mark.parametrize("app,extension,content,readback", [
    ("TextEdit", ".txt", "Freight ✓\nTwo", "Freight ✓\rTwo"),
    ("Pages", ".txt", "Garden plan\n", "Garden plan\n"),
    ("Numbers", ".csv", 'Product,Notes\r\nMint,"Fresh, green"\r\n', "Product\x1fNotes\x1eMint\x1fFresh, green"),
])
def test_only_the_opened_document_can_verify(tmp_path, app, extension, content, readback):
    path = tmp_path / ('user "quoted" name' + extension)
    path.write_text(content)
    with patch("subprocess.run") as run:
        run.return_value = CompletedProcess([], 0, ("read:" + readback + "\n").encode())
        assert open_document(app, path)
        args, = run.call_args.args
        assert args[:2] == ["/usr/bin/osascript", "-e"]
        assert args[3:] == [str(path)]
        assert path.name not in args[2] and content not in args[2]
        assert "set openedDoc to open sourceFile" in args[2]
        assert "front window" not in args[2] and "document 1" not in args[2]
        for reply in (b"read:different\n", b"unverified\n"):
            run.reset_mock()
            run.return_value = CompletedProcess([], 0, reply)
            assert not open_document(app, path)
            run.assert_called_once()


def test_automation_denied_opens_without_claiming_verification(tmp_path):
    path = tmp_path / "private.txt"
    path.write_text('tell application "Finder" to quit')
    denied = CompletedProcess([], 1, b"", b"Not authorized (-1743)")
    with patch("subprocess.run", side_effect=[denied, CompletedProcess([], 0)]) as run:
        assert not open_document("TextEdit", path)
        assert path.read_text() not in run.call_args_list[0].args[0][2]
        assert run.call_args.args[0] == ["/usr/bin/open", "-b", "com.apple.TextEdit", str(path)]
        assert run.call_args.kwargs["check"]
    with patch("subprocess.run", side_effect=[denied, CalledProcessError(1, "open")]), pytest.raises(OSError):
        open_document("TextEdit", path)
    with patch("subprocess.run", side_effect=[denied, TimeoutExpired("open", 10)]):
        assert not open_document("TextEdit", path)


def test_never_targets_other_apps_or_indirect_files(tmp_path):
    path = tmp_path / "private.txt"
    path.write_text("Idea")
    link = tmp_path / "alias.txt"
    link.symlink_to(path)
    with patch("subprocess.run") as run:
        for app, file in [("Finder", path), ("Numbers", path), ("Pages", link),
                          ("TextEdit", Path("relative.txt")), ("TextEdit", tmp_path / "missing.txt")]:
            with pytest.raises(OSError):
                open_document(app, file)
        run.assert_not_called()


def test_delayed_mac_confirmation_never_reopens_or_claims_failure(tmp_path):
    path = tmp_path / "review.csv"
    path.write_text("item,total\nfee,450\n")
    with patch("subprocess.run", side_effect=TimeoutExpired("osascript", 20)) as run:
        assert open_document("Numbers", path) is False
        run.assert_called_once()
