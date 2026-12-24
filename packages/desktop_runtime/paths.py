"""Resolve COMPANY_OS_DATA_DIR with OS-conventional fallbacks for packaged apps."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def data_root(*, create: bool = False) -> Path:
    """Return the writable data directory.

    Priority:
    1. COMPANY_OS_DATA_DIR (set by Tauri supervisor or operator)
    2. Repo-relative `data/` (dev / make company-os-dev)
    """
    override = os.environ.get("COMPANY_OS_DATA_DIR", "").strip()
    if override:
        path = Path(override).expanduser().resolve()
    else:
        path = repo_root() / "data"
    if create:
        path.mkdir(parents=True, exist_ok=True)
        (path / "ventures").mkdir(exist_ok=True)
        (path / "backups").mkdir(exist_ok=True)
    return path


def venture_workspace_root(workspace_slug: str, data_directory: Path) -> Path:
    from desktop_runtime.hosted import _is_local

    root = Path.home() / "Documents" / "Supymem" / "ventures"
    selected = root / workspace_slug
    if _is_local() and not (selected.exists() or selected.is_symlink()):
        return data_directory / "workspaces"
    return root


def workspace_suffix(venture_id: str) -> str:
    return re.sub(r"[^a-z0-9]", "", venture_id.lower())[-6:] or "local"


def saved_project_slug(venture_id: str, *, required_file: str | None = None) -> str | None:
    """A display-name change must not redirect an edit to a fresh folder."""
    from core.artifact_policy import read_file, safe_name

    data = data_root()
    record = safe_name(f"ventures/{venture_id}/workspace.json")
    if not (data / record).exists():
        return None
    try:
        saved = json.loads(read_file(data, record))
        path = Path(saved["path"])
        slug = path.name
        # Landing-page builds have their own job-specific suffix.
        if not slug.endswith("-" + workspace_suffix(venture_id)):
            return None
        if (saved["venture_id"] == venture_id and len(slug) <= 64 and re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", slug)
                and path == venture_workspace_root(slug, data).resolve() / slug and not path.is_symlink()
                and read_file(path, ".supymem-venture").decode().strip() == venture_id):
            if required_file:
                read_file(path, required_file)
            return slug
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raise ValueError("terminal_workspace_owner_unconfirmed")


def os_conventional_app_data_dir() -> Path:
    """Platform app-data path used by the desktop shell (doc 90 §6).

    Prefers ``Supymem``. If only a leftover ``CompanyOS`` folder exists (older
    installs), keep using it so data is not orphaned. The Tauri supervisor
    migrates the folder on first launch of the renamed app.
    """
    home = Path.home()
    if sys.platform == "darwin":
        support = home / "Library" / "Application Support"
        new, legacy = support / "Supymem", support / "CompanyOS"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming"))
        new, legacy = base / "Supymem", base / "CompanyOS"
    else:
        xdg = Path(os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share"))
        new, legacy = xdg / "supymem", xdg / "companyos"
    if new.exists() or not legacy.exists():
        return new
    return legacy
