"""One local file is one independent trial. Only counts and the source name leave this reader."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from desktop_runtime.paths import data_root
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.secrets.detect import looks_like_secret

MAX_BYTES = 1_000_000

REHEARSAL_NOTICE = "Simulated results do not show customer adoption."
_PRACTICE = re.compile(
    r"^simulated\b|\b(?:simulat(?:e|ing|ion)|rehears(?:e|al)|dry[ -]run|practice (?:run|pilot)|"
    r"(?:simulated|mock|synthetic|fictional) (?:[\w-]+ ){0,2}"
    r"(?:observations?|participants?|users?|customers?|teams?|results?|pilot|trial|run|cohort))\b", re.I)


def is_rehearsal(goal: str) -> bool:
    """Use the approved goal, including on older watches. A file cannot change its purpose."""
    goal = " ".join(goal.split())
    return any(not re.search(r"\b(?:no|not|never|don't|don’t|without|rather than|instead of) (?:a |any )?$",
                             goal[:match.start()], re.I) for match in _PRACTICE.finditer(goal))


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    op: Literal[">=", "<="]
    value: int = Field(ge=0)


class Pilot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    goal: str = Field(min_length=1, max_length=800)
    sample_size: int = Field(ge=1, le=1000)
    rules: list[Rule] = Field(min_length=1, max_length=8)
    days: int = Field(default=7, ge=1, le=365)
    daily_budget_usd: float = Field(default=0, ge=0, le=50, allow_inf_nan=False)
    revise_id: str | None = Field(default=None, pattern=r"^doc_[A-Za-z0-9_-]{1,120}$")
    conversation_id: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def valid_criteria(self):
        fields = {rule.field for rule in self.rules}
        if len(fields) != len(self.rules) or fields.intersection({"id", "evidence"}):
            raise ValueError("Choose distinct check columns separate from id and evidence.")
        for rule in self.rules:
            if not 0 <= rule.value <= self.sample_size or (
                    rule.op == ">=" and not rule.value or rule.op == "<=" and rule.value == self.sample_size):
                raise ValueError("Choose a meaningful threshold within the sample size.")
        if looks_like_secret(self.goal):
            raise ValueError("Leave credentials out of the pilot goal.")
        if self.revise_id and not self.daily_budget_usd:
            raise ValueError("Set a daily limit for private revisions, or watch without revising.")
        return self


def folder(venture_id: str, watch_id: str | None = None, *, create: bool = False) -> Path:
    """The founder may open this directory but cannot supply another path."""
    parts = ("ventures", venture_id, "pilot") + ((watch_id,) if watch_id else ())
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", part) for part in parts):
        raise HTTPException(404, "Open a saved venture first.")
    path = data_root(create=create)
    for component in parts:
        path /= component
        if path.is_symlink() or path.exists() and not path.is_dir():
            raise HTTPException(409, "Restore the original pilot folder before checking files.")
        if create:
            path.mkdir(exist_ok=True, mode=0o700)
    return path


def snapshot(venture_id: str, watch_id: str, known) -> tuple[list[str], list[Path]]:
    """Stat only direct files. A quiet watch performs no reads, model calls or job creation."""
    files = []
    root = folder(venture_id, watch_id)
    if root.is_dir():
        for path in root.iterdir():
            if path.name.startswith(".") or path.suffix.lower() not in {".csv", ".json"}:
                continue
            entry = path.lstat()
            if stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1:
                files.append((entry.st_mtime_ns, path.name, entry.st_size, entry.st_ino, entry.st_ctime_ns))
    known = set(known)
    stamps, changed = [], []
    for item in sorted(files):
        stamp = hashlib.sha256(json.dumps(item).encode()).hexdigest()
        stamps.append(stamp)
        if stamp not in known:
            changed.append(root / item[1])
    return stamps, changed


@dataclass(frozen=True)
class Trial:
    fingerprint: str
    file: str
    decision: Literal["pass", "hold", "incomplete"]
    summary: str
    counts: dict[str, int]
    observations: tuple[str, ...] = ()

    def fresh(self, used: set[str]) -> Trial:
        if used.isdisjoint(self.observations):
            return self
        return Trial(self.fingerprint, self.file, "incomplete",
                     "Some observations were already counted. Give each new test its own note or source.", {})


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError
    return record


def _flag(value, *, from_csv: bool) -> bool:
    if isinstance(value, bool):
        return value
    if from_csv and isinstance(value, str):
        options = {"1": True, "true": True, "0": False, "false": False}
        if value.strip().lower() in options:
            return options[value.strip().lower()]
    raise ValueError


def read(path: Path, policy: Pilot) -> Trial:
    # A changed file is a new candidate. A symlink, directory or hard link is never a trial.
    with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise OSError("Unexpected pilot file")
        data = handle.read(MAX_BYTES + 1)
        if os.fstat(handle.fileno()).st_mtime_ns != before.st_mtime_ns:
            raise OSError("Pilot file is still changing")
    return evaluate(data, path.name, policy)


def evaluate(data: bytes, name: str, policy: Pilot) -> Trial:
    from_csv = name.lower().endswith(".csv")
    if looks_like_secret(name) or not re.fullmatch(r"[\w .-]{1,160}", name):
        name = "Pilot file"

    def incomplete(reason: str) -> Trial:
        return Trial(hashlib.sha256(data).hexdigest(), name, "incomplete", reason, {})

    if len(data) > MAX_BYTES:
        return incomplete("Keep one pilot file below 1 MB.")
    try:
        text = data.decode("utf-8-sig")
        if from_csv:
            reader = csv.DictReader(io.StringIO(text), strict=True)
            columns = reader.fieldnames or []
            if len(set(columns)) != len(columns):
                raise ValueError
            rows = list(reader)
        else:
            rows = json.loads(text, object_pairs_hook=_unique)
    except (ValueError, csv.Error, RecursionError):
        return incomplete("I couldn't read this file. Use a JSON array or CSV with one row per test.")
    if not isinstance(rows, list) or len(rows) != policy.sample_size:
        return incomplete(f"Provide exactly {policy.sample_size} rows in one file. I kept earlier trials separate.")
    ids, observations = set(), {}
    columns = {"id", "evidence", *(rule.field for rule in policy.rules)}
    for row in rows:
        if not isinstance(row, dict) or set(row) != columns:
            return incomplete("Each test needs its own row with an id, evidence and the agreed check columns.")
        identifier, proof = row.get("id"), row.get("evidence")
        if not isinstance(identifier, str) or not identifier.strip() or identifier.strip().casefold() in ids:
            return incomplete("Give each test a distinct anonymous id.")
        proof = " ".join(proof.split()).casefold() if isinstance(proof, str) else ""
        if proof in {"", "-", "n/a", "none", "unknown", "null", "no evidence"} or proof in observations:
            return incomplete("Give each test a separate evidence note or source reference.")
        ids.add(identifier.strip().casefold())
        try:
            observations[proof] = {rule.field: _flag(row.get(rule.field), from_csv=from_csv) for rule in policy.rules}
        except ValueError:
            return incomplete("Use true or false for every check. A missing answer is unknown.")

    fingerprint = hashlib.sha256(json.dumps(observations, sort_keys=True).encode()).hexdigest()
    counts = {}
    summary = []
    passed = True
    for rule in policy.rules:
        count = counts[rule.field] = sum(item[rule.field] for item in observations.values())
        minimum = rule.op == ">="
        passed &= count >= rule.value if minimum else count <= rule.value
        summary.append(f"{rule.field.replace('_', ' ').capitalize()} {count}/{policy.sample_size} "
                       f"({'at least' if minimum else 'at most'} {rule.value} required).")
    # Store one-way identifiers only. Reusing a note with changed flags cannot clear a release hold.
    keys = tuple(hashlib.sha256(proof.encode()).hexdigest() for proof in observations)
    return Trial(fingerprint, name, "pass" if passed else "hold", " ".join(summary), counts, keys)
