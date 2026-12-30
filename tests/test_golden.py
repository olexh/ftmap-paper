"""Check that two offline runs agree with each other and the committed snapshot."""

import json
import re

import pytest

from golden import GOLDEN, compare, run_golden, snapshot


@pytest.fixture(scope="module")
def golden_run(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("golden"))
    run_golden(out)
    return out


def test_two_identical_scripted_runs_write_the_same_bytes(tmp_path):
    first, second = str(tmp_path / "a"), str(tmp_path / "b")
    run_golden(first)
    run_golden(second)
    assert snapshot(first) == snapshot(second)


def test_the_fixture_corpus_matches_the_committed_golden(golden_run):
    live, committed = compare(golden_run)
    if live != committed:
        moved = sorted(set(live) ^ set(committed)) or sorted(
            name for name in live if live[name] != committed.get(name))
        pytest.fail(
            f"Fixture outputs differ from the committed snapshot. Changed files: {moved}\n"
            "For an intentional change, regenerate and review the diff.\n"
            "FTMAP_GOLDEN_UPDATE=1 uv run --frozen --offline pytest tests/test_golden.py")


def test_the_golden_corpus_exercises_the_paths_it_claims_to(golden_run):
    """Require all five fixtures and both single and composite keys."""
    committed = json.loads(GOLDEN.read_text(encoding="utf-8"))
    mappings = {name: entry["content"] for name, entry in committed.items()
                if name.endswith("mapping.yml")}
    assert len(mappings) >= 3, "fewer mapping documents than fixtures"

    # A composite key occupies a single synthetic field.
    documents = "\n".join(mappings.values())
    assert "__ck_" in documents, "no multi-column key survived into a mapping"
    assert re.search(r"- c\d+__key", documents), "no single-column key"

    ids = [entry for name, entry in committed.items()
           if name.endswith("entities.ftm.json") and "entity_ids" in entry]
    assert ids, "no entity ids recorded"
    schemas = {schema for entry in ids for schema, _ in entry["entity_ids"]}
    assert len(schemas) > 1, f"only one schema emitted: {schemas}"

    run = next(entry["content"] for name, entry in committed.items()
               if name.endswith("run.json"))
    assert run["sources"] == 5, f"{run['sources']} of 5 fixtures ran"
    assert run["failed"] == 0, run["failures"]
    assert run["statements"] > 1000, run["statements"]
