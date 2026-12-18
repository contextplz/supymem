"""Open one freshly generated venture document and check its native readback."""

import csv
import io
import os
import subprocess
from pathlib import Path

# Only the reference returned by open is in scope. Imported iWork documents
# may have no source path. Never fall back to a front window or document name.
_NUMBERS = """
        set theTable to table 1 of sheet 1 of openedDoc
        set linesRead to {}
        repeat with r in rows of theTable
            set fieldsRead to formatted value of cells of r
            repeat with i from 1 to count fieldsRead
                if item i of fieldsRead is missing value then set item i of fieldsRead to ""
            end repeat
            set AppleScript's text item delimiters to character id 31
            set end of linesRead to fieldsRead as text
        end repeat
        set AppleScript's text item delimiters to character id 30
        return "read:" & (linesRead as text)
"""
_APPS = {
    "TextEdit": ("com.apple.TextEdit", ".txt", 'return "read:" & (text of openedDoc as text)'),
    "Pages": ("com.apple.iWork.Pages", ".txt", 'return "read:" & (body text of openedDoc as text)'),
    "Numbers": ("com.apple.iWork.Numbers", ".csv", _NUMBERS),
}


def open_document(app: str, path: Path) -> bool:
    """True only for matching app content. False means the request was dispatched but is unverified."""
    if app not in _APPS:
        raise OSError("Unsupported document app")
    bundle, extension, readback = _APPS[app]
    if (not path.is_absolute() or path.suffix != extension or path.is_symlink()
            or not path.is_file() or path.stat().st_uid != os.getuid() or path.stat().st_nlink != 1):
        raise OSError("Expected a new venture document")
    expected = path.read_text(encoding="utf-8-sig")
    if app == "Numbers":
        if "\x1e" in expected or "\x1f" in expected:
            raise OSError("Unsupported spreadsheet characters")
        expected = "\x1e".join("\x1f".join(row) for row in csv.reader(io.StringIO(expected)))
    script = f"""on run argv
    set sourceFile to POSIX file (item 1 of argv)
    tell application id "{bundle}"
        set openedDoc to open sourceFile
        try
            if class of openedDoc is list then set openedDoc to item 1 of openedDoc
            {readback}
        on error
            return "unverified"
        end try
    end tell
end run"""
    try:
        result = subprocess.run(["/usr/bin/osascript", "-e", script, str(path)],
                                capture_output=True, timeout=45)
    except subprocess.TimeoutExpired:
        # The app may already have imported the file. Never dispatch it twice.
        return False
    except OSError:
        result = None
    if result is not None and result.returncode and b"(-1712)" in result.stderr:
        return False
    if result is None or result.returncode:
        # Launch Services can open a document without Automation permission.
        try:
            subprocess.run(["/usr/bin/open", "-b", bundle, str(path)],
                           check=True, capture_output=True, timeout=10)
        except subprocess.TimeoutExpired:
            return False
        except subprocess.CalledProcessError as exc:
            raise OSError("Could not open the venture document") from exc
        return False
    return result.stdout.removesuffix(b"\n").replace(b"\r\n", b"\n").replace(b"\r", b"\n") == (
        "read:" + expected).encode()
