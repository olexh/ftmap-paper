"""Compare scripted runs on five fixtures with tests/golden/corpus.json.

Keep public metadata and entity IDs. Hash files that can contain cell values. For an
intentional change, review the diff after running

    FTMAP_GOLDEN_UPDATE=1 uv run --frozen --offline pytest tests/test_golden.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from followthemoney import model as ftm_model

from ftmap.config import Config
from ftmap.fsutil import SnapshotStore
from ftmap.pipeline import run_corpus
from ftmap.plan.prompt import (BINDING_MARKER, EDGE_MARKER, REPAIR_MARKER,
                               STRUCTURE_MARKER)
from ftmap.plan.response_schema import UNMAPPED
from ftmap.vocab.catalogue import Catalogue

REPO = Path(__file__).resolve().parent.parent
FIXTURES = str(Path(__file__).parent / "fixtures")
GOLDEN = Path(__file__).parent / "golden" / "corpus.json"

# `c12: Прізвище | filled 100% | distinct 87% | ...` in either prompt.
_COLUMN = re.compile(r"^(c\d+): ")
_DISTINCT = re.compile(r"distinct (\d+)%")
_FILLED = re.compile(r"filled (\d+)%")
# `  person (Person) -> Person:name (Name)` inside a candidates line.
_CANDIDATE = re.compile(r"^(\w+) \([^)]+\) -> ([\w:]+)")

# Only these reports can be stored in full after normalization.
_PUBLISHABLE = {"summary.json", "run.json", "workspace.json"}

# Keep the artifact names even when their digests vary between runs.
_HASHED = ("artifacts",)

_VOLATILE = ("run_id", "started_at", "finished_at", "root", "path",
             "ftmap_version", "followthemoney_version", "duration_seconds",
             "committed_at", "created_at", "updated_at")


# Generation IDs combine a timestamp with a random suffix.
_GENERATION = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{8}")


def _scrub(text: str, out_dir: str, run_id: str | None) -> str:
    """Mask run-specific path segments while retaining the directory layout."""
    text = text.replace(out_dir, "<out>").replace(str(REPO), "<repo>")
    text = _GENERATION.sub("<gen>", text)
    return text.replace(run_id, "<run>") if run_id else text


class GoldenClient:
    """Pick the first active candidate and exercise a composite key."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system, user, schema, max_tokens=None):
        self.calls += 1
        if STRUCTURE_MARKER in user:
            return self._structure(user)
        if EDGE_MARKER in user:
            return self._edge(user)
        if REPAIR_MARKER in user:
            # Decline rejected bindings instead of retrying them in the scripted run.
            return {"bindings": [{"column": c, "binding": UNMAPPED,
                                  "why": "golden"}
                                 for c in _columns(user)]}
        return self._binding(user)

    def _structure(self, user: str) -> dict:
        ranked = _ranked_columns(user)
        if not ranked:
            return {"subject": None, "entities": [], "edges": []}
        entities = [{"key": "person", "schema": "Person", "keys": [ranked[0]]}]
        if len(ranked) >= 3:
            entities.append({"key": "org", "schema": "Organization",
                             "keys": sorted(ranked[1:3])})
        return {"subject": "Person", "entities": entities, "edges": []}

    def _edge(self, user: str) -> dict:
        offered = _combinations(user)
        return {"edges": [{"edge": offered[0]}] if offered else []}

    def _binding(self, user: str) -> dict:
        bindings = []
        candidates: dict[str, str] = {}
        column = None
        for line in user.splitlines():
            match = _COLUMN.match(line)
            if match:
                column = match.group(1)
            elif column and line.startswith("  candidates: "):
                candidates[column] = line.removeprefix("  candidates: ")
                bindings.append({
                    "column": column,
                    "binding": _first_live_candidate(
                        line.removeprefix("  candidates: ")),
                    "why": "golden: first offered candidate",
                })
                column = None
        assert BINDING_MARKER in user
        # Keep one binding on the second entity so validation retains its composite key.
        if not any(b["binding"].startswith("org|") for b in bindings):
            for binding in reversed(bindings):
                offered = candidates.get(binding["column"], "")
                for candidate in offered.split(";"):
                    match = _CANDIDATE.match(candidate.strip())
                    if match is None or match.group(1) != "org":
                        continue
                    binding["binding"] = f"org|{match.group(2)}"
                    binding["why"] = "golden: keeps the second entity alive"
                    break
                else:
                    continue
                break
        return {"bindings": bindings}


def _first_live_candidate(offered: str) -> str:
    """Skip deprecated properties because the suite treats warnings as errors."""
    for candidate in offered.split(";"):
        match = _CANDIDATE.match(candidate.strip())
        if match is None:
            continue
        schema_name, _, prop_name = match.group(2).partition(":")
        schema = ftm_model.get(schema_name)
        prop = schema.get(prop_name) if schema else None
        if prop is not None and not prop.deprecated:
            return f"{match.group(1)}|{match.group(2)}"
    return UNMAPPED


def _columns(text: str) -> list[str]:
    return [m.group(1) for line in text.splitlines()
            if (m := _COLUMN.match(line))]


def _ranked_columns(structure_prompt: str) -> list[str]:
    """Rank potential keys by distinctness, then by fill rate."""
    scored: list[tuple[int, int, str]] = []
    for line in structure_prompt.splitlines():
        match = _COLUMN.match(line)
        if not match:
            continue
        distinct = _DISTINCT.search(line)
        filled = _FILLED.search(line)
        scored.append((-int(distinct.group(1)) if distinct else 0,
                       -int(filled.group(1)) if filled else 0,
                       match.group(1)))
    scored.sort()
    return [column for _, _, column in scored]


def _combinations(edge_prompt: str) -> list[str]:
    """The `Schema|source|target` lines the edge prompt offers, in order."""
    return [line.strip() for line in edge_prompt.splitlines()
            if line.startswith("  ") and line.count("|") == 2]


def run_golden(out_dir: str) -> dict:
    """The five tracked fixtures through the whole pipeline, scripted."""
    return run_corpus(FIXTURES, Config.load(None), Catalogue.load(),
                      GoldenClient(), out_dir)


def _normalize(obj):
    """Mask volatile values but retain their field names for comparison."""
    if isinstance(obj, dict):
        out = {}
        for k, v in sorted(obj.items()):
            if k in _VOLATILE:
                out[k] = "<volatile>"
            elif k in _HASHED:
                # Content hashes vary with the run ID and absolute paths.
                out[k] = {name: "<sha256>" for name in sorted(v)}
            else:
                out[k] = _normalize(v)
        return out
    if isinstance(obj, list):
        return [_normalize(v) for v in obj]
    return obj


def _entity_ids(path: Path) -> list[list[str]]:
    """Sort schema and ID pairs to make the comparison independent of output order."""
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                entity = json.loads(line)
                out.append([entity.get("schema"), entity.get("id")])
    return sorted(out)


def _run_id(out_dir: str) -> str | None:
    from ftmap.workspace import open_workspace

    return open_workspace(out_dir).report().get("run_id")


def snapshot(out_dir: str) -> dict:
    """Every file the run wrote, scrubbed, digested and ordered."""
    root = Path(out_dir)
    run_id = _run_id(out_dir)
    files: dict[str, object] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = _GENERATION.sub("<gen>", str(path.relative_to(root)))
        mode = oct(path.stat().st_mode & 0o777)
        if name.startswith(SnapshotStore.DIRNAME + os.sep):
            # Snapshot filenames already contain the input digest.
            files[name] = {"mode": mode, "bytes": path.stat().st_size,
                           "content_addressed": True}
            continue
        raw = path.read_bytes()
        try:
            text = _scrub(raw.decode("utf-8"), out_dir, run_id)
        except UnicodeDecodeError:
            files[name] = {"mode": mode, "bytes": len(raw), "binary": True,
                           "sha256": hashlib.sha256(raw).hexdigest()}
            continue
        entry: dict[str, object] = {
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "bytes": len(text.encode("utf-8")),
            "mode": mode,
        }
        if path.name in _PUBLISHABLE:
            entry["content"] = _normalize(json.loads(text))
            # The digest of a file holding a timestamp is itself volatile.
            del entry["sha256"], entry["bytes"]
        elif path.suffix == ".yml":
            # Mapping files contain column and property names.
            entry["content"] = text
            del entry["sha256"], entry["bytes"]
        elif path.name.endswith("entities.ftm.json"):
            entry["entity_ids"] = _entity_ids(path)
        files[name] = entry
    return files


def compare(out_dir: str) -> tuple[dict, dict]:
    """The live snapshot and the committed one, ready to assert on."""
    live = snapshot(out_dir)
    if os.environ.get("FTMAP_GOLDEN_UPDATE"):
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(
            json.dumps(live, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    return live, json.loads(GOLDEN.read_text(encoding="utf-8"))
