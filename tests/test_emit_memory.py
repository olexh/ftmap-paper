"""Compare collecting and streaming output for one million input rows.

The frame accounts for about a third of peak streaming memory. The 600 MB limit covers
the whole process, including the frame, and remains an expected failure.
"""

import pytest

from bench import measure

pytestmark = pytest.mark.slow

EMISSION_RSS_MB = 600

# The original measurement showed a 38% saving.
MIN_SAVING = 0.30

ROWS = 1_000_000

_COMMON = """
from emit_probe import build
from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import read_source
from ftmap.plan.compile import compile_mapping, normalize_frame
from ftmap.plan.validate import ValidatedPlan
from ftmap.vocab.catalogue import Catalogue

path = build(DIRECTORY, ROWS)
cfg, cat = Config.load(None), Catalogue.load()
frame = build_frame(read_source(path)[0], path, "a" * 64, "aaaaaaaaaaaa/", cfg)
vplan = ValidatedPlan(
    subject="Person",
    entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}], edges=[],
    bindings=[{"column": f"c{i}", "prop": q, "entity": "person",
               "type_name": t, "why": ""}
              for i, (q, t) in enumerate([("Person:idNumber", "identifier"),
                                          ("Person:name", "name"),
                                          ("Person:position", "string"),
                                          ("Person:notes", "text")])],
    decisions=[])
normalized = DIRECTORY + "/n.csv"
normalize_frame(frame, vplan, normalized)
mapping = compile_mapping(vplan, frame, normalized)
"""

_COLLECTING = _COMMON + """
from ftmap.build.emit import summarise, write_entities, write_statements
from ftmap.build.execute import execute
from ftmap.normalize.report import write_rejects

entities, statements, rejects = execute(mapping, vplan, frame, cat, "b", {})
write_statements(statements, DIRECTORY + "/s.csv")
write_rejects(rejects, DIRECTORY + "/r.jsonl")
write_entities(entities, DIRECTORY + "/e.json")
summarise(frame, vplan, entities, statements, rejects, cat, cfg, {})
result = {"statements": len(statements), "entities": len(entities)}
"""

_STREAMING = _COMMON + """
from ftmap.build.emit import (Tally, statement_writer, summarise_tally,
                              write_entities)
from ftmap.build.execute import execute_into
from ftmap.normalize.report import reject_writer

tally = Tally()
with reject_writer(DIRECTORY + "/r.jsonl") as write_reject, \\
        statement_writer(DIRECTORY + "/s.csv") as write_statement:
    def keep_reject(x):
        tally.add_reject(x)
        write_reject(x)

    def keep_statement(x):
        tally.add_statement(x, cat)
        write_statement(x)

    entities = execute_into(mapping, vplan, frame, cat, "b", {},
                            on_statement=keep_statement, on_reject=keep_reject)
for entity in entities:
    tally.add_entity(entity)
write_entities(entities, DIRECTORY + "/e.json")
summarise_tally(frame, vplan, tally, cat, cfg, {})
result = {"statements": tally.statements, "entities": len(entities)}
"""


def _run(body: str, directory, rows: int):
    return measure(f"DIRECTORY = {str(directory)!r}\nROWS = {rows}\n" + body,
                   timeout=2400)


def test_streaming_removes_the_statement_and_reject_lists(tmp_path):
    """Verify equal output counts before comparing memory use."""
    collecting = _run(_COLLECTING, tmp_path / "collect", ROWS)
    streaming = _run(_STREAMING, tmp_path / "stream", ROWS)

    assert streaming.result == collecting.result, (
        "the two paths produced different output")
    assert streaming.result["statements"] == ROWS * 4
    assert streaming.result["entities"] == ROWS

    saved = 1 - streaming.peak_mb / collecting.peak_mb
    assert saved >= MIN_SAVING, (
        f"collecting={collecting}  streaming={streaming}  saved {saved:.0%}, "
        f"expected at least {MIN_SAVING:.0%}")


@pytest.mark.xfail(
    strict=True,
    reason="Loading the full CSV into memory exceeds the 600 MB process limit.",
)
def test_the_registered_total_ceiling(tmp_path):
    streaming = _run(_STREAMING, tmp_path / "total", ROWS)
    assert streaming.peak_mb < EMISSION_RSS_MB, str(streaming)


# Flag changes in either direction so a growing stage cannot hide behind the other.
FRAME_SHARE_FLOOR = 0.25
FRAME_SHARE_CEILING = 0.45


def test_where_the_peak_is_spent_is_what_the_docstring_says(tmp_path):
    """Measure the frame and the full run in separate processes."""
    frame_only = measure(f"""
from emit_probe import build
from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import read_source

path = build({str(tmp_path / "frame")!r}, {ROWS})
frame = build_frame(read_source(path)[0], path, "a" * 64, "aaaaaaaaaaaa/",
                    Config.load(None))
result = {{"rows": len(frame.rows)}}
""", timeout=2400)
    streaming = _run(_STREAMING, tmp_path / "full", ROWS)

    assert frame_only.result["rows"] == ROWS
    share = frame_only.peak_mb / streaming.peak_mb
    assert FRAME_SHARE_FLOOR <= share <= FRAME_SHARE_CEILING, (
        f"frame={frame_only}  full={streaming}  share={share:.2f}, expected "
        f"{FRAME_SHARE_FLOOR}-{FRAME_SHARE_CEILING}. "
        "Compare peak memory for CSV loading and streaming separately.")
