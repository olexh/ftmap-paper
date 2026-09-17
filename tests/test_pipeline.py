import json
import os

import followthemoney
import openpyxl
import pytest

from ftmap.config import Config
from ftmap.inventory import inventory
from ftmap.pipeline import (PublishRefused, _apply_overrides, run_corpus,
                            run_source)
from ftmap.plan.compile import NO_ENTITY_REASON
from ftmap.plan.prompt import BINDING_MARKER
from ftmap.plan.validate import ValidatedPlan
from ftmap.vocab.catalogue import Catalogue
from ftmap.workspace import open_workspace

CFG = Config.load(None)
CAT = Catalogue.load()


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class ScriptedClient:
    """Return a fixed structure, then bind the columns in each request."""

    def __init__(self):
        self.calls = 0

    def complete(self, system, user, schema, max_tokens=None):
        self.calls += 1
        if BINDING_MARKER not in user:
            return {"subject": "Person",
                    "entities": [{"key": "person", "schema": "Person", "keys": ["c0"]}],
                    "edges": []}
        out = []
        for line in user.splitlines():
            if line.startswith("c") and ":" in line:
                cid = line.split(":", 1)[0].strip()
                prop = "Person:name" if cid == "c0" else "Person:birthDate"
                out.append({"column": cid, "binding": f"person|{prop}", "why": "x"})
        return {"bindings": out}


# Read committed generations through the workspace API.
def _sdir(out, safe_id):
    return open_workspace(out).source_dir(safe_id)


def _mapping(out, safe_id):
    return open_workspace(out).mapping_path(safe_id)


def _report(out):
    return open_workspace(out).report()


def _corpus(tmp_path):
    d = tmp_path / "corpus"
    d.mkdir()
    (d / "a.csv").write_text("ПІБ,Дата народження\nКоваленко Іван,17.09.1980\n",
                             encoding="utf-8")
    wb = openpyxl.Workbook()
    wb.active.title = "перший"
    wb.active.append(["ПІБ", "Дата народження"])
    wb.active.append(["Шевченко Ольга", "01.02.1990"])
    wb.save(d / "b.xlsx")
    return str(d)


def test_inventory_expands_workbooks_to_one_source_per_sheet(tmp_path):
    refs = inventory(_corpus(tmp_path))
    assert len(refs) == 2
    ids = {r.source_id for r in refs}
    assert all("/" in i for i in ids)
    assert len({r.sha256 for r in refs}) == 2


def test_run_source_writes_every_artefact(tmp_path):
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    summary = run_source(refs[0], CFG, CAT, ScriptedClient(), "run1", out)
    d = _sdir(out, summary["safe_id"])
    for name in ("profile.json", "plan.json", "plan.validated.json",
                 "normalized.csv", "rejects.jsonl", "decisions.jsonl",
                 "entities.ftm.json", "statements.csv", "summary.json"):
        assert os.path.exists(os.path.join(d, name)), name
    assert os.path.exists(_mapping(out, summary["safe_id"]))


def test_the_run_report_says_which_prompts_produced_it(tmp_path):
    out = str(tmp_path / "work")
    report = run_corpus(_corpus(tmp_path), CFG, CAT, ScriptedClient(), out)
    assert set(report["prompts"]) == {"structure", "edge", "binding"}
    assert all(len(v) == 12 for v in report["prompts"].values())


def test_run_corpus_merges_and_reports_totals(tmp_path):
    out = str(tmp_path / "work")
    report = run_corpus(_corpus(tmp_path), CFG, CAT, ScriptedClient(), out)
    assert report["sources"] == 2
    assert report["duplicates"] == 0
    merged = os.path.join(open_workspace(out).aggregate_dir(), "entities.ftm.json")
    with open(merged, encoding="utf-8") as fh:
        lines = [json.loads(l) for l in fh]
    assert len(lines) == 2
    assert report["entities"]["Person"] == 2


def test_run_id_does_not_collide_across_two_runs_of_the_same_corpus(tmp_path):
    root = _corpus(tmp_path)
    first = run_corpus(root, CFG, CAT, ScriptedClient(), str(tmp_path / "work1"))
    second = run_corpus(root, CFG, CAT, ScriptedClient(), str(tmp_path / "work2"))
    assert first["run_id"] != second["run_id"]


def test_run_json_records_versions_and_the_start_time(tmp_path):
    out = str(tmp_path / "work")
    report = run_corpus(_corpus(tmp_path), CFG, CAT, ScriptedClient(), out)
    assert report["ftmap_version"] == "0.1.0"
    assert report["followthemoney_version"] == followthemoney.__version__
    assert report["started_at"]  # non-empty ISO 8601 timestamp
    # A deterministic run explicitly records that no model answered.
    assert report["model_id"] == "not_applicable"
    assert report["model_revision"] == "not_applicable"


def test_run_corpus_processes_a_duplicate_file_once_and_reports_it(tmp_path):
    d = tmp_path / "corpus"
    d.mkdir()
    content = "ПІБ,Дата народження\nКоваленко Іван,17.09.1980\n"
    (d / "a.csv").write_text(content, encoding="utf-8")
    (d / "a_copy.csv").write_text(content, encoding="utf-8")
    out = str(tmp_path / "work")

    report = run_corpus(str(d), CFG, CAT, ScriptedClient(), out)
    assert report["sources"] == 1
    assert report["duplicates"] == 1
    assert report["duplicate_sources"][0]["path"].endswith("a_copy.csv")
    assert report["duplicate_sources"][0]["duplicate_of"].endswith("a.csv")

    with open(os.path.join(open_workspace(out).aggregate_dir(), "statements.csv"), encoding="utf-8") as fh:
        stmt_lines = fh.readlines()
    assert len(stmt_lines) == 3  # header + name + birthDate, from ONE source


def test_every_value_bearing_artefact_is_owner_only(tmp_path):
    """A model explanation can repeat a cell value verbatim."""
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    summary = run_source(refs[0], CFG, CAT, ScriptedClient(), "run1", out)
    d = _sdir(out, summary["safe_id"])
    for name in ("profile.json", "plan.json", "plan.validated.json",
                 "decisions.jsonl", "normalized.csv", "rejects.jsonl",
                 "entities.ftm.json", "statements.csv"):
        mode = oct(os.stat(os.path.join(d, name)).st_mode)[-3:]
        assert mode == "600", f"{name} is {mode}"
    assert oct(os.stat(os.path.join(d, "summary.json")).st_mode)[-3:] == "644"


def test_a_root_that_cannot_be_walked_is_not_an_empty_corpus(tmp_path):
    """Directory traversal can silently swallow an access error."""
    with pytest.raises(FileNotFoundError):
        inventory(str(tmp_path / "does-not-exist"))


def test_a_source_that_raises_is_reported_not_swallowed(tmp_path):
    d = tmp_path / "corpus"
    d.mkdir()
    (d / "broken.xlsx").write_bytes(b"not really a workbook")
    out = str(tmp_path / "work")
    report = run_corpus(str(d), CFG, CAT, ScriptedClient(), out)
    assert report["failed"] == 1
    assert report["failures"][0]["path"].endswith("broken.xlsx")


def test_run_json_failures_carry_no_model_output_only_a_stable_code(tmp_path):
    """The public report must omit exception text that could include input data."""
    d = tmp_path / "corpus"
    d.mkdir()
    (d / "broken.xlsx").write_bytes(b"not really a workbook")
    out = str(tmp_path / "work")

    report = run_corpus(str(d), CFG, CAT, ScriptedClient(), out)
    assert oct(os.stat(os.path.join(open_workspace(out).aggregate_dir(), "run.json")).st_mode)[-3:] == "644"
    failure = report["failures"][0]
    assert set(failure) == {"path", "sheet", "error_type", "code"}

    failures_path = os.path.join(open_workspace(out).aggregate_dir(), "failures.jsonl")
    assert oct(os.stat(failures_path).st_mode)[-3:] == "600"
    full = json.loads(_read(failures_path).splitlines()[0])
    assert full["error_type"] == failure["error_type"]
    assert full["code"] == failure["code"]
    assert "error" in full and "traceback" in full

    # Stable: rerunning the same broken source raises from the same site.
    report2 = run_corpus(str(d), CFG, CAT, ScriptedClient(), out)
    assert report2["failures"][0]["code"] == failure["code"]


def test_rerun_is_byte_identical(tmp_path):
    root, out = _corpus(tmp_path), str(tmp_path / "work")
    run_corpus(root, CFG, CAT, ScriptedClient(), out)
    first = _read(os.path.join(open_workspace(out).aggregate_dir(), "entities.ftm.json"))
    run_corpus(root, CFG, CAT, ScriptedClient(), out)
    assert _read(os.path.join(open_workspace(out).aggregate_dir(), "entities.ftm.json")) == first


def test_a_crash_on_rerun_leaves_the_committed_generation_untouched(tmp_path, monkeypatch):
    """Failure after validation must leave the previous generation intact."""
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    good = run_source(refs[0], CFG, CAT, ScriptedClient(), "run1", out)
    d = _sdir(out, good["safe_id"])
    before = {name: _read(os.path.join(d, name))
             for name in ("plan.validated.json", "decisions.jsonl",
                          "entities.ftm.json", "statements.csv", "summary.json")}
    mapping_path = _mapping(out, good["safe_id"])
    mapping_before = _read(mapping_path)

    def boom(*a, **k):
        raise RuntimeError("simulated FtM rejection of the rerun's mapping")

    monkeypatch.setattr("ftmap.pipeline.execute_into", boom)
    with pytest.raises(RuntimeError):
        run_source(refs[0], CFG, CAT, ScriptedClient(), "run2", out)

    for name, content in before.items():
        assert _read(os.path.join(d, name)) == content, name
    assert _read(mapping_path) == mapping_before
    workspace = open_workspace(out)
    assert workspace.source_ids() == [good["safe_id"]]
    assert workspace.source_dir(good["safe_id"]) == d
    assert not any(".rollback-" in n for n in os.listdir(out))
    staging = os.path.join(out, ".staging")
    assert not os.path.isdir(staging) or os.listdir(staging) == []


def _vplan():
    return ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[], bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": "names"},
        ])


def test_an_override_naming_a_property_the_entity_does_not_carry_is_rejected():
    """A valid property name may still be incompatible with the target schema."""
    v = _apply_overrides(_vplan(), {
        "c1": {"prop": "Membership:role", "entity": "person", "why": "x"},
    }, CAT)
    assert [b["column"] for b in v.bindings] == ["c0"]
    d = [d for d in v.decisions if d.column == "c1"][0]
    assert d.verdict == "rejected" and "does not carry" in d.reason


def test_an_override_naming_an_undeclared_entity_is_rejected_not_silently_dropped():
    v = _apply_overrides(_vplan(), {
        "c1": {"prop": "Person:name", "entity": "ghost", "why": "x"},
    }, CAT)
    assert [b["column"] for b in v.bindings] == ["c0"]
    d = [d for d in v.decisions if d.column == "c1"][0]
    assert d.verdict == "rejected" and "not declared" in d.reason


def test_an_override_with_no_declared_entities_and_no_entity_named_does_not_crash():
    empty = ValidatedPlan(subject=None, entities=[], edges=[], bindings=[])
    v = _apply_overrides(empty, {
        "c0": {"prop": "Person:name", "why": "x"},
    }, CAT)
    assert v.bindings == []
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "rejected"


def test_an_override_onto_a_property_the_model_already_bound_takes_it_over():
    """A reviewer’s assignment takes precedence over a model suggestion."""
    v = _apply_overrides(_vplan(), {
        "c1": {"prop": "Person:name", "entity": "person", "why": "the real name"},
    }, CAT)
    assert [b["column"] for b in v.bindings] == ["c1"]
    d = [d for d in v.decisions if d.column == "c0"][-1]
    assert d.verdict == "unmapped" and d.decided_by == "analyst"
    assert "the analyst bound Person:name to c1" in d.reason


class TwoColumnsOneProperty:
    """Map every input column to the same name property."""

    def complete(self, system, user, schema, max_tokens=None):
        if BINDING_MARKER not in user:
            return {"subject": "Person",
                    "entities": [{"key": "person", "schema": "Person", "keys": ["c0"]}],
                    "edges": []}
        return {"bindings": [
            {"column": line.split(":", 1)[0].strip(),
             "binding": "person|Person:name", "why": "x"}
            for line in user.splitlines() if line.startswith("c") and ":" in line
        ]}


def test_the_column_that_shares_a_property_is_bound_not_lost(tmp_path):
    """Each contributing column needs its own entry in the ledger."""
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    summary = run_source(refs[0], CFG, CAT, TwoColumnsOneProperty(), "run1", out)
    cov = summary["coverage"]
    assert cov["c0"]["status"] == "bound"
    assert cov["c1"]["status"] == "bound"
    assert cov["c1"]["values"] == cov["c1"]["offered"] > 0
    assert all(c["unaccounted"] == 0 for c in cov.values())
    assert summary["coverage_totals"]["unaccounted"] == 0
    assert summary["coverage_totals"]["accounting_valid"] is True
    shared = [d for d in _decisions(summary) if d["column"] == "c1"
              and d["decided_by"] == "rule" and d["verdict"] == "accepted"]
    assert shared and "c0 also binds Person:name" in shared[-1]["reason"]


def _decisions(summary):
    import json as _json
    path = os.path.join(os.path.dirname(summary["mapping"]), "decisions.jsonl")
    with open(path, encoding="utf-8") as fh:
        return [_json.loads(line) for line in fh if line.strip()]


def test_a_shared_property_is_written_as_one_multi_column_source(tmp_path):
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    summary = run_source(refs[0], CFG, CAT, TwoColumnsOneProperty(), "run1", out)
    with open(summary["mapping"], encoding="utf-8") as fh:
        text = fh.read()
    assert "columns:" in text
    assert "- c0" in text and "- c1" in text
    assert "column: c1" not in text


class NoEntitySurvives:
    """Propose a subject incompatible with the only declared participant."""

    calls = 0

    def complete(self, system, user, schema, max_tokens=None):
        if BINDING_MARKER not in user:
            return {"subject": "Vehicle",
                    "entities": [{"key": "org", "schema": "Organization",
                                  "keys": ["c0"]}]}
        return {"bindings": []}


def test_a_source_whose_plan_declares_no_entity_is_declined_not_failed(tmp_path):
    """Record the declined source even when no mapping can be built."""
    out = str(tmp_path / "work")
    report = run_corpus(_corpus(tmp_path), CFG, CAT, NoEntitySurvives(), out)

    assert report["failed"] == 0 and report["failures"] == []
    assert report["sources"] == 2 and report["declined"] == 2
    assert {s["safe_id"] for s in report["declined_sources"]} == set(
        report["summaries"])

    # Declined columns stay in the denominator.
    assert report["columns"]["total"] == 4 and report["columns"]["mapped"] == 0
    assert report["statements"] == 0
    corpus = report["coverage"]
    assert corpus["columns"] == 4
    assert corpus["values"] > 0
    assert corpus["declined"] == corpus["values"]
    assert corpus["offered"] == 0 and corpus["unaccounted"] == 0


def test_a_declined_source_says_why_in_summary_and_in_decisions(tmp_path):
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    summary = run_source(refs[0], CFG, CAT, NoEntitySurvives(), "run1", out)
    d = _sdir(out, summary["safe_id"])

    assert summary["declined"] == NO_ENTITY_REASON
    assert summary["entities"] == {} and summary["statements"] == 0
    lines = [json.loads(l) for l in _read(os.path.join(d, "decisions.jsonl"))
             .splitlines()]
    declines = [l for l in lines if l["verdict"] == "declined"]
    assert len(declines) == 1
    assert declines[0]["column"] is None and declines[0]["reason"] == summary["declined"]
    for name in ("profile.json", "plan.json", "plan.validated.json",
                 "normalized.csv", "rejects.jsonl", "decisions.jsonl",
                 "entities.ftm.json", "statements.csv", "summary.json"):
        assert os.path.exists(os.path.join(d, name)), name
    assert _read(os.path.join(d, "entities.ftm.json")) == ""
    assert summary["mapping"] is None


def test_a_rerun_that_declines_publishes_no_mapping_at_all(tmp_path):
    """A declined rerun must not expose the previous mapping as current."""
    refs = inventory(_corpus(tmp_path))
    out = str(tmp_path / "work")
    mapped = run_source(refs[0], CFG, CAT, ScriptedClient(), "run1", out)
    first_mapping = mapped["mapping"]
    assert os.path.exists(first_mapping)

    declined = run_source(refs[0], CFG, CAT, NoEntitySurvives(), "run2", out)
    assert declined["declined"] == NO_ENTITY_REASON
    assert declined["mapping"] is None
    workspace = open_workspace(out)
    assert not os.path.exists(workspace.mapping_path(refs[0].safe_id))
    # The previous generation retains its mapping.
    assert os.path.exists(first_mapping)
    assert first_mapping != workspace.mapping_path(refs[0].safe_id)


def test_a_workbook_is_parsed_once_per_run_not_once_per_sheet(tmp_path, monkeypatch):
    """Multiple worksheets share one parsed workbook per run."""
    import ftmap.pipeline as pipeline

    d = tmp_path / "corpus"
    d.mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "перший"
    wb.active.append(["ПІБ", "Дата народження"])
    wb.active.append(["Шевченко Ольга", "01.02.1990"])
    for name in ("другий", "третій"):
        ws = wb.create_sheet(name)
        ws.append(["ПІБ", "Дата народження"])
        ws.append(["Коваленко Іван Петрович", "17.09.1980"])
    wb.save(d / "b.xlsx")

    parses: list[str] = []
    real = pipeline.read_source

    def counting(path):
        parses.append(path)
        return real(path)

    monkeypatch.setattr(pipeline, "read_source", counting)
    report = run_corpus(str(d), CFG, CAT, ScriptedClient(), str(tmp_path / "out"))

    assert report["sources"] == 3, "three sheets is three sources"
    assert len(parses) == 1, f"one workbook, one parse; got {len(parses)}"


def test_two_workbooks_are_each_parsed_once(tmp_path, monkeypatch):
    """Limit the cache to the workbook currently being processed."""
    import ftmap.pipeline as pipeline

    d = tmp_path / "corpus"
    d.mkdir()
    # The inventory deduplicates identical files by digest.
    for name, who in (("a.xlsx", "Шевченко Ольга"), ("b.xlsx", "Коваленко Іван")):
        wb = openpyxl.Workbook()
        wb.active.append(["ПІБ", "Дата народження"])
        wb.active.append([who, "01.02.1990"])
        wb.create_sheet("другий").append(["ПІБ", who])
        wb.save(d / name)

    parses: list[str] = []
    real = pipeline.read_source
    monkeypatch.setattr(pipeline, "read_source",
                        lambda p: (parses.append(p), real(p))[1])
    out = str(tmp_path / "out")
    run_corpus(str(d), CFG, CAT, ScriptedClient(), out)
    assert len(parses) == 2, [os.path.basename(p) for p in parses]
    assert all(p.startswith(os.path.join(out, ".snapshots")) for p in parses), \
        parses


def _two_source_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    # Use different content to keep both files in the inventory.
    for name, value in (("a.xlsx", "Коваленко Іван"), ("b.xlsx", "Петренко Ольга")):
        wb = openpyxl.Workbook()
        wb.active.title = "арк"
        wb.active.append(["ПІБ"])
        wb.active.append([value])
        wb.save(corpus / name)
    return str(corpus)


def test_on_progress_reports_every_source_in_order(tmp_path):
    seen = []
    run_corpus(_two_source_corpus(tmp_path), CFG, CAT, ScriptedClient(),
               str(tmp_path / "work"), on_progress=seen.append)

    kinds = [event["kind"] for event in seen]
    assert kinds == ["source_started", "source_done"] * 2
    assert seen[0]["total"] == 2
    assert seen[0]["index"] == 0 and seen[2]["index"] == 1
    assert all(event["safe_id"] for event in seen)


def test_stop_ends_the_run_between_sources_and_the_manifest_says_so(tmp_path):
    out = str(tmp_path / "work")
    report = run_corpus(_two_source_corpus(tmp_path), CFG, CAT, ScriptedClient(),
                        out, stop=lambda: True)

    assert report["cancelled"] is True
    assert report["sources"] == 0
    with open(os.path.join(open_workspace(out).aggregate_dir(), "run.json"), encoding="utf-8") as fh:
        assert json.load(fh)["cancelled"] is True


def test_stop_after_the_first_source_keeps_that_source(tmp_path):
    """Keep completed sources but mark the cancelled run incomplete."""
    seen = []

    def stop() -> bool:
        return len([e for e in seen if e["kind"] == "source_done"]) >= 1

    report = run_corpus(_two_source_corpus(tmp_path), CFG, CAT, ScriptedClient(),
                        str(tmp_path / "work"), on_progress=seen.append, stop=stop)
    assert report["cancelled"] is True
    assert report["sources"] == 1


def test_a_run_with_neither_hook_is_unchanged(tmp_path):
    corpus = tmp_path / "one"
    corpus.mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "арк"
    wb.active.append(["ПІБ"])
    wb.active.append(["Коваленко Іван"])
    wb.save(corpus / "a.xlsx")

    report = run_corpus(str(corpus), CFG, CAT, ScriptedClient(),
                        str(tmp_path / "work"))
    assert report["cancelled"] is False
    assert report["sources"] == 1


def test_the_manifest_says_when_the_run_ended(tmp_path):
    import datetime
    import json as _json

    out = str(tmp_path / "work")
    fixtures = os.path.join(os.path.dirname(__file__), "fixtures")
    run_corpus(os.path.join(fixtures, "deputies_popolo.csv"), CFG, CAT,
               ScriptedClient(), out)
    with open(os.path.join(open_workspace(out).aggregate_dir(), "run.json"), encoding="utf-8") as fh:
        report = _json.load(fh)
    assert report["finished_at"], "a finished run says when it finished"
    start = datetime.datetime.fromisoformat(report["started_at"])
    end = datetime.datetime.fromisoformat(report["finished_at"])
    assert end >= start


def test_a_model_backed_run_records_its_revision_and_producing_model(tmp_path):
    class Provenanced(ScriptedClient):
        def model_provenance(self):
            return {"revision": "qwen3.6-35b-a3b-ud-q4-k-xl/llamacpp-b1234",
                    "producing_model": "Qwen3.6-35B-A3B"}

    report = run_corpus(_corpus(tmp_path), CFG, CAT, Provenanced(),
                        str(tmp_path / "work"))
    assert report["model_revision"] == "qwen3.6-35b-a3b-ud-q4-k-xl/llamacpp-b1234"
    assert report["model_id"] == "Qwen3.6-35B-A3B"


def _json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def test_every_sheet_and_every_rerun_reads_one_snapshot_of_the_workbook(tmp_path):
    """All sheets of a workbook should share the same immutable input."""
    from ftmap.fsutil import SnapshotStore

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "перший"
    wb.active.append(["ПІБ"])
    wb.active.append(["Коваленко Іван"])
    wb.create_sheet("другий").append(["ПІБ"])
    wb["другий"].append(["Шевченко Ольга"])
    wb.save(corpus / "a.xlsx")

    out = str(tmp_path / "work")
    first = run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    assert first["sources"] == 2

    stored = [p for p in (tmp_path / "work" / SnapshotStore.DIRNAME).rglob("*")
              if p.is_file()]
    assert len(stored) == 1, "two sheets of one workbook took two snapshots"

    before = stored[0].stat().st_ino
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    assert stored[0].stat().st_ino == before


def test_editing_the_input_after_inventory_cannot_change_what_is_emitted(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.csv").write_text("ПІБ\nКоваленко Іван\n", encoding="utf-8")
    out = str(tmp_path / "work")
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    safe_id = _report(out)["summaries"][0]
    with open(os.path.join(_sdir(out, safe_id), "statements.csv"), encoding="utf-8") as fh:
        before = fh.read()

    # Replacing the input must leave the original snapshot untouched.
    (corpus / "a.csv").write_text("ПІБ\nЗовсім інше\n", encoding="utf-8")
    from ftmap.fsutil import SnapshotStore
    store = SnapshotStore(out)
    digest = _json(os.path.join(_sdir(out, safe_id), "summary.json"))["source"]["sha256"]
    assert store.verify(digest, ".csv")
    with open(os.path.join(_sdir(out, safe_id), "statements.csv"), encoding="utf-8") as fh:
        assert fh.read() == before


def test_a_tampered_snapshot_stops_a_rerun_before_it_writes_anything(tmp_path):
    """Check the snapshot before changing any output."""
    from ftmap.fsutil import SnapshotMismatch, SnapshotStore
    from ftmap.inventory import inventory

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.csv").write_text("ПІБ\nКоваленко Іван\n", encoding="utf-8")
    out = str(tmp_path / "work")
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    safe_id = _report(out)["summaries"][0]
    entities = os.path.join(_sdir(out, safe_id), "entities.ftm.json")
    with open(entities, encoding="utf-8") as fh:
        before = fh.read()

    store = SnapshotStore(out)
    refs = inventory(str(corpus), snapshots=store)
    with open(refs[0].snapshot, "w", encoding="utf-8") as fh:
        fh.write("ПІБ\nпідмінено\n")

    with pytest.raises(SnapshotMismatch):
        run_source(refs[0], CFG, CAT, ScriptedClient(), "run2", out)
    with open(entities, encoding="utf-8") as fh:
        assert fh.read() == before


def test_a_full_corpus_run_applies_the_decisions_already_on_record(tmp_path):
    """A full rerun must honour saved overrides as a single-source rerun does."""
    from ftmap.review.store import DecisionStore

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.csv").write_text("ПІБ,Посада\nКоваленко Іван,депутат\n",
                                  encoding="utf-8")
    out = str(tmp_path / "work")
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)

    store = DecisionStore(out)
    safe_id = open_workspace(out).source_ids()[0]
    store.record(safe_id, "c1", "Person:position", "person", "analyst says so")

    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    workspace = open_workspace(out)
    assert workspace.entry(safe_id).override_revision == 1
    with open(os.path.join(workspace.source_dir(safe_id), "statements.csv"),
              encoding="utf-8") as fh:
        assert "position" in fh.read()

    # Use a fresh workspace to get predictions without saved overrides.
    baseline = str(tmp_path / "baseline")
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), baseline)
    fresh = open_workspace(baseline)
    with open(os.path.join(fresh.source_dir(fresh.source_ids()[0]),
                           "statements.csv"), encoding="utf-8") as fh:
        assert "position" not in fh.read()


def test_a_failed_rerun_leaves_the_corpus_staleness_alone(tmp_path):
    """A failed attempt leaves the previous source generation current."""
    from ftmap.review.store import DecisionStore

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.csv").write_text("ПІБ\nКоваленко Іван\n", encoding="utf-8")
    out = str(tmp_path / "work")
    run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    before = open_workspace(out)
    generation = before.entry(before.source_ids()[0]).generation
    assert before.stale_sources() == []

    class Boom(ScriptedClient):
        def complete(self, system, user, schema, max_tokens=None):
            raise RuntimeError("the model is gone")

    refs = inventory(str(corpus))
    with pytest.raises(RuntimeError):
        run_source(refs[0], CFG, CAT, Boom(), "run2", out)

    after = open_workspace(out)
    assert after.entry(after.source_ids()[0]).generation == generation
    assert after.stale_sources() == []
    assert after.publication_grade()


def test_publishing_a_failed_run_does_not_make_it_publication_grade(tmp_path):
    """Rebuilding aggregates must preserve any recorded source failures."""
    from ftmap.pipeline import publish_corpus
    from ftmap.workspace import open_workspace

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "good.csv").write_text("код,ПІБ\nUA1,Коваленко Іван\n",
                                     encoding="utf-8")
    # A file the readers cannot open: one real failure, and the run says so.
    (corpus / "broken.xlsx").write_bytes(b"not a workbook at all")

    out = str(tmp_path / "work")
    report = run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    assert report["failed"] == 1, report["failures"]
    assert report["incomplete"] is True
    assert open_workspace(out).publication_grade() is False
    model_id, revision = report["model_id"], report["model_revision"]

    published = publish_corpus(out, CFG, CAT)

    assert published["incomplete"] is True, "a publish un-failed a source"
    assert published["failed"] == 1
    assert open_workspace(out).publication_grade() is False
    assert published["model_id"] == model_id
    assert published["model_revision"] == revision


def test_republishing_a_run_that_had_a_duplicate_file(tmp_path):
    """Use the original duplicate count when republishing."""
    from ftmap.pipeline import publish_corpus

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    text = "ПІБ,Посада\nКоваленко Іван,депутат\n"
    (corpus / "a.csv").write_text(text, encoding="utf-8")
    (corpus / "b.csv").write_text(text, encoding="utf-8")

    out = str(tmp_path / "work")
    report = run_corpus(str(corpus), CFG, CAT, ScriptedClient(), out)
    assert report["duplicates"] == 1
    assert report["sources"] == 1, "the duplicate must not be run twice"
    recorded = report["duplicate_sources"]
    assert recorded[0]["path"].endswith("b.csv")
    assert recorded[0]["duplicate_of"].endswith("a.csv")

    published = publish_corpus(out, CFG, CAT)

    assert published["duplicates"] == 1
    assert published["duplicate_sources"] == recorded
    assert _report(out)["duplicate_sources"] == recorded


def test_only_selects_sources_by_path_sheet_or_id_and_keeps_inventory_order():
    from ftmap.inventory import SourceRef
    from ftmap.pipeline import select_sources

    def ref(path, sheet, sid):
        return SourceRef(path=path, sheet_index=0, sheet=sheet, sha256="a" * 64,
                         size=1, ext=".xlsx", source_id=sid)
    refs = [ref("/c/Періоди.xlsx", "1. Звіт", "f83e/1. Звіт"),
            ref("/c/Періоди.xlsx", "2. Облік", "f83e/2. Облік"),
            ref("/c/Каталог.csv", "", "b29b/")]
    assert select_sources(refs, None) == refs
    assert select_sources(refs, []) == refs
    assert [r.sheet for r in select_sources(refs, ["Звіт"])] == ["1. Звіт"]
    assert [r.sheet for r in select_sources(refs, ["звіт"])] == []
    assert [r.path for r in select_sources(refs, ["Каталог", "b29b/"])] == ["/c/Каталог.csv"]
    assert [r.sheet for r in select_sources(refs, ["Облік", "Звіт"])] == ["1. Звіт", "2. Облік"]
