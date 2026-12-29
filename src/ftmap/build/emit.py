# src/ftmap/build/emit.py
"""Writing the outputs, and the one that may be published.

`summary.json` is value-free and is the only artefact intended to leave this
machine. `test_summary_contains_no_value_from_the_source` is what keeps that
true: it asserts on the actual strings of the fixture, so a future field that
leaks a value fails a test rather than a review.
"""

from __future__ import annotations

import csv
from collections import Counter
from contextlib import contextmanager

from ftmap.fsutil import json_line, open_private
from ftmap.io.frame import column_values
from ftmap.normalize.canonical import (FREE_TYPES, MULTIVALUE_JOIN,
                                       MULTIVALUE_TYPES, canonicalize,
                                       column_evidence)
from ftmap.plan.claims import claim, column_order
from ftmap.plan.response_schema import UNMAPPED
from ftmap.normalize.report import RejectTally

# What "no evidence supports this" means. `FREE_TYPES` includes `entity`, but
# an edge reference never went through a canonicalizer and `validate` checked
# it against the edge schema's endpoint ranges — a stronger guarantee than "the
# type accepts any string". Folding those in inflated the reported share from
# 99/264 to 231/396 on a real source, purely as a function of how many edges
# the source declares. This number is about free-text bindings.
UNFALSIFIABLE_TYPES = FREE_TYPES - {"entity"}




# The fields followthemoney's own stream has. `execute` tags each entity with
# the plan key that produced it — bookkeeping this pipeline needs to say how
# many instances a declaration made, and a field no FtM reader knows, so it
# stays out of the artefact any FtM tool must be able to read.
FTM_ENTITY_FIELDS = ("id", "schema", "properties")


def write_entities(entities: list[dict], path: str) -> None:
    with open_private(path) as fh:
        for e in entities:
            record = {k: v for k, v in e.items() if k in FTM_ENTITY_FIELDS}
            fh.write(json_line(record))


STATEMENT_FIELDS = ["entity_id", "schema", "prop", "value", "value_raw",
                    "file", "sheet", "column_id", "header", "row", "sha256",
                    "run_id", "decided_by", "canonicalizer", "matchable",
                    "plan_entity"]


def write_statements(statements, path: str) -> None:
    with statement_writer(path) as write:
        for s in statements:
            write(s)


@contextmanager
def statement_writer(path: str):
    """A sink that writes each statement as it is produced.

    Same bytes, same order, same mode as `write_statements` — the same writer,
    opened once and handed out — so a streaming run and a collecting run
    produce byte-identical files. `tests/test_execute.py` asserts that, because
    "the fast path writes something slightly different" is the failure this
    shape invites.
    """
    with open_private(path) as fh:
        writer = csv.DictWriter(fh, fieldnames=STATEMENT_FIELDS)
        writer.writeheader()
        yield lambda statement: writer.writerow(statement.to_dict())


def write_decisions(decisions, path: str) -> None:
    """Owner-only FROM THE FIRST BYTE: a Decision's `reason` is the model's own
    `why` for accepted and unmapped verdicts, and that text was measured to
    quote cell values. This opened at the umask and chmod-ed afterwards, so on
    a source with many columns the file was world readable for the whole of
    the write."""
    with open_private(path) as fh:
        for d in decisions:
            fh.write(json_line(d.to_dict()))


# Which accounting this summary speaks. Version 1 assumed one binding per
# column; `column -> bindings` made that false, and on the first polymorphic
# corpus run the single ledger booked every bloc's statements against one count
# of the column's values and published `unaccounted: -63 019` — a signed total
# in which +7 737 of real loss and -70 756 of legitimate fan-out cancelled.
# Version 2 is two ledgers: a source-value disposition counting every cell
# once, and a claim ledger reconciling each binding against its own rows.
COVERAGE_SCHEMA = 2

STATUSES = ("bound", "structural", "dropped", "unmapped", "undecided")
# The disposition of a column's source values, mutually exclusive and each
# non-negative — see `ledgers` for the equality this exists to publish.
COVERAGE_FIELDS = ("values", "offered", "rejected", "declined", "structural",
                   "outside_selection", "unaccounted")
# The claim-level reconciliation fields `coverage_totals` folds. `shortfall`
# and `over_emission` are BOTH non-negative and are never allowed to cancel:
# their signed sum is exactly the number version 1 published, and it hid each
# behind the other.
CLAIM_TOTAL_FIELDS = ("claims", "expected", "emitted", "rejected",
                      "shortfall", "over_emission")


def coverage(frame, vplan, statements, rejects) -> dict:
    """The disposition ledger alone, from materialized lists — the
    list-taking compatibility form of `ledgers`, for focused tests and
    direct callers. The pipeline itself goes through `summarise_tally`."""
    return ledgers(frame, vplan, _fold_output(statements, rejects))[0]


def _fold_output(statements, rejects) -> "Tally":
    """The counters `ledgers` reads, without a catalogue to ask about types.

    Three of them were re-implemented here, keyed by hand exactly as
    `add_statement` keys them — two implementations of one attribution, and
    the ledgers cannot close if they ever disagree. `cat=None` is the whole
    difference: without a catalogue the unfalsifiable share cannot be
    answered, and `ledgers` never asks for it.
    """
    tally = Tally()
    for s in statements:
        tally.add_statement(s, None)
    for r in rejects:
        tally.add_reject(r)
    return tally


def _selection_of(vplan) -> dict:
    """Which rows each declared thing is built from: thing key -> filter.

    An edge is built from its endpoints' rows: `validate` only accepts an edge
    whose endpoints share one selection and `compile_queries` places it in
    their query, so an edge-bound column — a Membership's `role` — is covered
    exactly where its endpoints are. Without this the edge key looked
    unfiltered, the column read as covered on every row, and each role value on
    a non-selected row landed in `unaccounted`.
    """
    selection_of = {e["key"]: e["filter"] for e in vplan.entities
                    if e.get("filter")}
    for edge in vplan.edges:
        want = selection_of.get(edge["source"])
        if want is not None:
            selection_of[edge["key"]] = want
    return selection_of


def _alias_map(vplan) -> dict:
    """The positional aliases `structure` publishes, shared with `ledgers` so
    a claim row and a structure row name one entity the same way."""
    alias = {e["key"]: f"e{i}" for i, e in enumerate(vplan.entities)}
    alias.update({g["key"]: f"g{i}" for i, g in enumerate(vplan.edges)})
    return alias


def bound_evidence(frame, vplan) -> dict:
    """`column_evidence` for every bound column the frame holds, computed once.

    Three stages ask the same question of the same columns — `normalize_frame`
    writes the deliverable with it, `execute` records which canonicalizer
    produced each value, and `ledgers` counts what the cells were worth — and
    each derived it again from the frame: a full materialization of every
    bound column plus a regex pass over every value, three times per source.
    `pipeline.run_source` computes it once and hands it to all of them.

    A bound column the frame does not hold is left out rather than raising:
    `validate` cannot produce one, but an analyst override is not checked
    against the frame, and the ledgers report it with `values: 0`.
    """
    index = {c.id: c.index for c in frame.columns}
    return {col: column_evidence(column_values(frame, col))
            for col in sorted({b["column"] for b in vplan.bindings})
            if col in index}


def _cell_canon(raw, type_name: str, evidence, memo: dict):
    """One cell canonicalized once, as (canonical value | None, refused parts,
    parts the engine reads).

    The one place that question is answered, so the two ledgers cannot answer
    it differently and leave the arithmetic unable to close. A partly accepted
    pack is worth its whole length: `12345;WORD` is two values the source held
    — one the engine reads out of the canonical form, one `normalize_frame`
    wrote a reject line for — and counting only the surviving half would hide
    the loss this exists to publish. A cell refused whole is one refused value,
    returned as (None, 1).

    `memo` is per column: registers repeat a handful of values over thousands
    of rows, and canonicalizing each distinct string once keeps a second full
    pass off the largest sources. The third element is memoized with the other
    two because `_parts` under the COLUMN's canonical type is a function of
    the canonical value alone, and it was recomputed per row despite that.
    """
    if raw is None:
        return (None, 0, 0)
    text = str(raw)
    if not text.strip():
        return (None, 0, 0)
    got = memo.get(text)
    if got is None:
        result = canonicalize(text, type_name, evidence)
        if not result.ok:
            # Refused whole: one value, already rejected by `normalize_frame`
            # over every row, counted once here.
            got = (None, 1, 0)
        else:
            value = result.value or ""
            got = (value, len(result.refused), _parts(value, type_name))
        memo[text] = got
    return got


def _parts(value: str | None, type_name: str) -> int:
    """How many values the engine reads out of one canonical cell, under one
    binding's type — the accounting twin of `compile._binding_source`, which
    sets `split` per BINDING type, not per the type the column was normalized
    under. The 2026-08-31 ledger counted every claim under the column's
    canonical type and refuted itself on OFAC: an identifier claim over a
    text-normalized column splits `id1;id2` into two statements where the
    canonical count saw one cell, and the difference published as an impossible
    `over_emission`. Distinct parts, because the engine's `EntityProxy` keeps
    one copy of a repeated value and the statement loop writes one statement
    per distinct value.
    """
    if not value:
        return 0
    if type_name not in MULTIVALUE_TYPES:
        return 1
    return len(dict.fromkeys(p for p in value.split(MULTIVALUE_JOIN) if p))


def ledgers(frame, vplan, tally: "Tally",
            evidence: dict | None = None) -> tuple[dict, list[dict]]:
    """The two ledgers of coverage schema 2: per-column source-value
    disposition, and per-claim statement reconciliation.

    The disposition ledger counts every source cell exactly once. Its equality,
    per column, is

        values == offered + rejected + declined + structural
                  + outside_selection + unaccounted

    and every term is non-negative by construction. `values` is counted HERE,
    from the source cells, never read back off a stage that produced the output
    — a count taken from the engine's own bookkeeping could only agree with
    itself. On a bound column a cell is counted under the column's CANONICAL
    type, the one `normalize_frame` wrote the deliverable with (that function's
    dict keeps the LAST surviving binding's `type_name`); counting under each
    claim's declared type would count one cell several ways and the identity
    could not close. A claim's `expected` reads the canonical VALUE under the
    claim's own split policy (`_parts`), because that is what
    `compile._binding_source` tells the engine to do; the claim row records
    both types.

    `status` says which question a row answers:

      bound       at least one binding survived; the cell's parts are
                  `offered` (the engine was given them), `rejected` (the
                  canonicalizer refused them), or `outside_selection` (no
                  binding's rows include this one).
      structural  no property binding, but the column is consumed as a
                  surviving entity's key or as a row-selection filter. Its
                  values are `structural`: used, not lost. Version 1 booked
                  exactly these as `dropped` — the war-sanctions filter
                  column, 5 621 values reported as loss while every derived
                  bloc was being selected on it.
      unmapped    declined with a reason; the values are `declined`, NOT
                  unaccounted. Declining is correct behaviour and calling it
                  a loss would make an honest abstention read as a defect.
      dropped     a binding or declaration existed and did not survive to
                  emission; the values are `unaccounted`: output was lost. A
                  key column whose declaration was dropped lands here, with
                  the drop recorded in `decisions`.
      undecided   no verdict about this column is on record at all. The
                  silent omission itself; if it appears, a stage stopped
                  writing down what it did.

    Precedence when a column is several of these at once is fixed and
    documented: bound beats structural beats the decision record, and `role`
    still says what else the column was ("key", "filter", "key+filter").

    The claim ledger records each surviving `(column, entity, property)`
    binding: which rows it selects (`filters` — column ids, never values),
    its declared and canonical types, how many parts its own rows offered
    (`expected`), how many statements the engine emitted for it (`emitted`),
    how many values the engine itself refused (`rejected`, the
    `stage: "emit"` reject lines), and the non-negative residuals

        shortfall     = max(0, expected - emitted - rejected)
        over_emission = max(0, -(expected - emitted - rejected))

    Statement fan-out — several blocs legitimately reading one column — lives
    here, where each claim reconciles against its OWN rows, instead of being
    subtracted from a single count of the column and driving it negative. One
    row per claim exactly: statements and engine rejects carry the plan entity
    key, so two same-schema declarations sharing a column and a property
    reconcile separately and their residuals cannot cancel.

    The denominator is every column, not the ones that survived — a binding
    rejected before emission and a source where no binding was made both used
    to report `coverage: {}`, and the emptiest run read as the cleanest. A
    bound column the frame does not hold cannot happen through `validate`, but
    an analyst override is not checked against the frame; it is reported with
    `values: 0` rather than dropped.

    `evidence` is `bound_evidence(frame, vplan)`, passed in when the caller has
    already paid for it — the pipeline does, once per source, for the three
    stages that read it. Derived here when it is not, so a direct caller and
    the pipeline read one column the same way.
    """
    index = {c.id: c.index for c in frame.columns}
    by_column: dict[str, list[dict]] = {}
    for b in vplan.bindings:
        by_column.setdefault(b["column"], []).append(b)
    # The column's one canonical type, mirroring `normalize_frame`'s
    # `{b["column"]: b for b in vplan.bindings}` — the deliverable is written
    # under the last surviving binding's type, so the accounting counts under
    # it too, or the two disagree about what a value is.
    canon_type = {col: bnds[-1]["type_name"] for col, bnds in by_column.items()}
    selection_of = _selection_of(vplan)
    alias = _alias_map(vplan)

    # One row per (column, plan entity, property). The first cut keyed on
    # (column, schema, property) because that is all a statement carried, and
    # two same-schema declarations sharing a column and a property shared one
    # row, where opposite residuals could cancel before the
    # shortfall/over-emission split (follow-up review P1). Statements and
    # engine rejects now carry the plan key.
    claims: dict[tuple, dict] = {}
    claim_of: dict[int, dict] = {}
    for col, bnds in by_column.items():
        for b in bnds:
            entity, local = claim(b)
            ckey = (col, entity, local)
            row = claims.get(ckey)
            if row is None:
                filt = selection_of.get(b["entity"])
                row = claims[ckey] = {
                    "column": col, "on": [alias.get(b["entity"])],
                    "prop": b["prop"],
                    "type": b["type_name"],
                    "canonical_type": canon_type[col],
                    "filters": [filt["column"]] if filt else [],
                    "expected": 0, "emitted": 0, "rejected": 0,
                }
            claim_of[id(b)] = row

    if evidence is None:
        evidence = bound_evidence(frame, vplan)
    disp = {col: {"offered": 0, "rejected": 0, "outside_selection": 0}
            for col in by_column}

    def cell(cells, column):
        j = index.get(column)
        if j is None or j >= len(cells):
            return None
        return cells[j]

    # Everything the row loop reads that cannot change inside it, per column:
    # the canonical type, the column's evidence, its own canonicalization memo,
    # its disposition row, the bindings that cover every row, and the ones that
    # ask a filter cell. `selection_of` was walked per binding per row though
    # it is fixed before the first one.
    work = []
    for col, bnds in by_column.items():
        if col not in evidence:
            continue
        unfiltered, filtered = [], []
        for b in bnds:
            want = selection_of.get(b["entity"])
            if want is None:
                unfiltered.append(b)
            else:
                filtered.append((b, want["column"], want["value"]))
        work.append((col, canon_type[col], evidence[col], {}, disp[col],
                     unfiltered, filtered))

    for cells in frame.rows:
        for col, ctype, ev, memo, d, unfiltered, filtered in work:
            value, ref, acc = _cell_canon(cell(cells, col), ctype, ev, memo)
            if not acc and not ref:
                continue
            covering = unfiltered
            if filtered:
                matched = [b for b, fcol, fval in filtered
                           if (got := cell(cells, fcol)) is not None
                           and str(got) == fval]
                covering = covering + matched if covering else matched
            if covering:
                d["offered"] += acc
                d["rejected"] += ref
                for b in covering:
                    # Under the claim's own split policy, not the canonical
                    # type's — see `_parts`. The disposition counts the cell
                    # once; a claim expects what the engine reads for THAT
                    # binding. Equal types are the ordinary case, and `acc` is
                    # already that number.
                    claim_of[id(b)]["expected"] += (
                        acc if b["type_name"] == ctype
                        else _parts(value, b["type_name"]))
            else:
                # No binding's rows include this one, so the whole worth of the
                # cell — refused parts included — is outside the selection.
                d["outside_selection"] += acc + ref

    for (col, entity, local), row in claims.items():
        row["emitted"] = tally.emitted_claims.get((col, entity, local), 0)
        row["rejected"] = tally.rejects.by_claim.get(
            (col, row["prop"], entity), 0)
        residual = row["expected"] - row["emitted"] - row["rejected"]
        row["shortfall"] = max(0, residual)
        row["over_emission"] = max(0, -residual)

    key_cols = {cid for e in vplan.entities for cid in (e.get("keys") or ())}
    # Off the pass `_selection_of` already made. An edge's entry there is its
    # source entity's own filter object, so the set of COLUMNS is the same one
    # walking `vplan.entities` produced.
    filter_cols = {want["column"] for want in selection_of.values()}
    columns = dict.fromkeys((*index, *by_column))
    status_of = _column_status(vplan, columns, by_column, key_cols,
                               filter_cols)

    out: dict[str, dict] = {}
    for col in columns:
        status = status_of[col]
        j = index.get(col)
        role = ("key+filter" if col in key_cols and col in filter_cols
                else "key" if col in key_cols
                else "filter" if col in filter_cols else None)
        row = dict.fromkeys(COVERAGE_FIELDS, 0)
        if status == "bound":
            d = disp[col]
            row.update(d)
            row["values"] = (d["offered"] + d["rejected"]
                             + d["outside_selection"])
        else:
            values = _filled_cells(frame, j)
            row["values"] = values
            field = {"structural": "structural", UNMAPPED: "declined",
                     "dropped": "unaccounted",
                     "undecided": "unaccounted"}[status]
            row[field] = values
        out[col] = {"status": status, "role": role, **row}
    claim_rows = [claims[k] for k in sorted(
        claims, key=lambda k: (column_order(k[0]), k[1] or "", k[2]))]
    return ({col: out[col] for col in sorted(out, key=column_order)},
            claim_rows)


def coverage_totals(cov: dict, claims: list[dict] | None = None) -> dict:
    """The same arithmetic over the whole source, so a run that produced
    nothing says so in one place that is always present.

    Per-column rows cannot say it alone: a source whose every column was
    honestly declined has `unaccounted == 0` on every row, correctly, and a
    reader scanning for a non-zero finds none. What makes the run legible is
    `values` next to `offered` — 652 220 against 0 on `reestrtz_2026_sample.csv`
    is not a number anyone reads as a success, whereas `coverage: {}` was, and
    `statements: 0` alone never carried its denominator.

    `accounting_valid` is the one boolean published, and it is about the
    LEDGER, not the pipeline: whether these numbers may be read as an
    accounting at all — every disposition non-negative, every row's identity
    closed, no claim emitting more than its own rows offered. A run can be
    honest about heavy loss and still be valid; a run whose ledger cancels a
    loss against a fan-out is not a measurement and no publication figure may
    be drawn from it, which `failed == 0` alone never detected.

    `shortfall` and `over_emission` are summed as themselves, never as a signed
    net: version 1's corpus `unaccounted: -63 019` was +7 737 of real loss and
    -70 756 of fan-out hiding each other.

    Every status is keyed even at zero, so `statuses.bound == 0` is a fact a
    consumer can read rather than a missing key.
    """
    statuses = dict.fromkeys(STATUSES, 0)
    statuses.update(Counter(a["status"] for a in cov.values()))
    rows_close = all(
        a["values"] == sum(a[f] for f in COVERAGE_FIELDS if f != "values")
        and all(a[f] >= 0 for f in COVERAGE_FIELDS)
        for a in cov.values())
    claims = claims or []
    # The claim rows are checked, not trusted. `ledgers` generates them
    # non-negative and residual-consistent by construction, but this function
    # is the validity verdict for whatever it is handed — an override, a
    # replay, a future refactor — and a gate inspecting only what today's
    # generator can produce is a gate in name (follow-up review P2). Per claim:
    # every count non-negative, and `expected + over_emission == emitted +
    # rejected + shortfall`.
    claim_fields = [f for f in CLAIM_TOTAL_FIELDS if f != "claims"]
    claims_close = all(
        all(c[f] >= 0 for f in claim_fields)
        and c["expected"] + c["over_emission"]
        == c["emitted"] + c["rejected"] + c["shortfall"]
        for c in claims)
    claim_sums = {f: sum(c[f] for c in claims) for f in claim_fields}
    return {"columns": len(cov), "statuses": statuses,
            **{f: sum(a[f] for a in cov.values()) for f in COVERAGE_FIELDS},
            "claims": {"claims": len(claims), **claim_sums},
            "accounting_valid": rows_close and claims_close
            and claim_sums["over_emission"] == 0}


def merge_totals(totals: list[dict]) -> dict:
    """Fold per-source `coverage_totals` into one row for a whole corpus.

    Here rather than in `pipeline` so the corpus manifest and a source's
    summary cannot drift into two shapes for one arithmetic. A corpus of zero
    readable sources folds to zeros rather than `{}`, for the same reason
    `coverage` no longer folds an empty run to `{}`.

    `accounting_valid` is the conjunction, never a majority: one source whose
    ledger does not close makes the corpus total unreadable as an accounting. A
    version-1 total carries no flag and no claim block, so folding one in
    leaves the corpus flag `False`.
    """
    out: dict = {"columns": 0, "statuses": dict.fromkeys(STATUSES, 0),
                 **dict.fromkeys(COVERAGE_FIELDS, 0),
                 "claims": dict.fromkeys(CLAIM_TOTAL_FIELDS, 0),
                 "accounting_valid": True}
    for t in totals:
        out["columns"] += t["columns"]
        for status, n in t["statuses"].items():
            out["statuses"][status] = out["statuses"].get(status, 0) + n
        for f in COVERAGE_FIELDS:
            out[f] += t.get(f, 0)
        for f in CLAIM_TOTAL_FIELDS:
            out["claims"][f] += (t.get("claims") or {}).get(f, 0)
        out["accounting_valid"] = (out["accounting_valid"]
                                   and bool(t.get("accounting_valid")))
    return out


def _filled_cells(frame, j: int | None) -> int:
    """How many cells of column `j` hold anything. What a column's values are
    worth when there is no accepted `type_name` to canonicalize them by."""
    if j is None:
        return 0
    return sum(1 for row in frame.rows
               if j < len(row) and row[j] is not None and str(row[j]).strip())


def _column_status(vplan, columns: dict, bound: dict, key_cols: set,
                   filter_cols: set) -> dict[str, str]:
    """What became of each column, one of `STATUSES`.

    Structural beats the decision record, and bound beats both. A column that
    is a surviving entity's key or row-selection filter is consumed even when
    no property binding survives on it — the war-sanctions filter column is
    rejected as a binding by `validate`'s own rule (an entity may not bind its
    own filter column) and is still what every derived bloc selects on; version
    1 read the rejection and reported 5 621 values `dropped`. A key or filter
    of a declaration that did NOT survive protects nothing.

    Anything else is read off `decisions`, the only record of a binding that
    did not survive — `vplan.bindings` holds the survivors by construction.

    The LAST word on a column wins: a column rejected on the first pass and
    then repaired is reported by what the repair settled on, so a recovered
    column is not counted as lost and a repair settling on `unmapped` reads as
    an abstention rather than a drop.

    An `accepted` verdict with no surviving binding is `dropped` too. It cannot
    arise from `validate`, which records a fresh rejection when it discards a
    binding whose entity went, but a future stage that removes a binding
    silently must not land in `undecided` and read as a bookkeeping gap.

    The guards keep this from reading a decision that is not about a binding:
    `decisions` also carries key-column verdicts, whose `prop` is `None`, and
    edge verdicts, whose `column` holds an EDGE KEY and whose `prop` holds a
    bare schema name. A binding's `prop` is a qname, so it has a colon; a
    column id is in `columns`.
    """
    verdicts: dict[str, str] = {}
    for d in vplan.decisions:
        col = d.column
        if col is None or col not in columns:
            continue
        if d.verdict == UNMAPPED:
            verdicts[col] = UNMAPPED
        elif d.prop and ":" in d.prop and d.verdict in ("accepted", "rejected"):
            verdicts[col] = d.verdict
    settled = {UNMAPPED: UNMAPPED, "rejected": "dropped", "accepted": "dropped"}
    return {col: ("bound" if col in bound
                  else "structural" if col in key_cols or col in filter_cols
                  else settled.get(verdicts.get(col), "undecided"))
            for col in columns}


def structure(vplan, instances: dict[str, int] | None = None) -> dict:
    """The graph the plan describes, in the value-free artefact.

    `summary.json` said what schemata came out and how each column's values
    were accounted for, and nothing about the shape in between: which entity a
    column was bound to, what an entity is keyed on, whether any edge exists.
    Measured against the phase-1 etalon (`docs/measurements/etalon/`), three of
    the largest failures live there and none is visible from the per-column
    rows:

      * an entity with `keys: []` emits one un-deduplicated entity per row —
        thirty copies of one court, 872 operator entities for 65 operators —
        while every column bound to it scores as agreement;
      * a source with no edge at all can score 12 agreements and 59 % precision
        and still produce a graph in which no supplier is connected to any
        purchase;
      * a column consumed as a key and never emitted as a property reads as a
        plain loss unless the key layer is on record.

    Aliases, not the model's own keys: the declared key is free-form model text
    (`^[a-z][a-z0-9_]{0,23}$`), the one field here a cell value could reach.
    Positional `e0`/`g0` ids carry the same information — which entity, which
    endpoints — and no text at all. `validate` keeps entities and edges in one
    key namespace, so one alias map over both is unambiguous.

    Everything else is vocabulary or a column id: schema names and qnames come
    from the closed FollowTheMoney catalogue, `keys` and the binding keys are
    `c<n>`. Nothing here is read off the source.
    """
    alias = _alias_map(vplan)
    return {
        # The column that selects the rows, never the value it selects on.
        # Which rows an entity is built from is structure — the difference
        # between "5 of 20 079 kinds" and "every row is every kind". The value
        # is a cell: `us_ofac_sdn` spells its kinds in FollowTheMoney's own
        # vocabulary, a Ukrainian register spells them `ФОП` and `Товариство`.
        # See `tests/test_boundary.py`.
        "entities": [{"id": alias[e["key"]], "schema": e["schema"],
                      "keys": list(e.get("keys") or []),
                      "filter": (e["filter"]["column"] if e.get("filter")
                                 else None),
                      # What the declaration produced. The schema census cannot
                      # separate two entities of one schema, nor show a
                      # declaration built from every row of a table holding
                      # several kinds: `us_ofac_sdn` emitted 20 054 Person from
                      # 7 456 Person rows and said `Person: 20054`, true of
                      # both plans. A count is not a value.
                      "instances": (instances or {}).get(e["key"], 0)}
                     for e in vplan.entities],
        # An edge's `keys` are its OWN key columns — the proceeding number a
        # Debt is keyed on — not the endpoints' fields its identity also
        # reads; the scorer pairs an etalon entity of an edge schema on them.
        "edges": [{"id": alias[g["key"]], "schema": g["schema"],
                   "source": alias.get(g["source"]),
                   "target": alias.get(g["target"]),
                   "keys": list(g.get("keys") or [])}
                  for g in vplan.edges],
        # Entity-typed properties `validate` attached between declared
        # entities — a qname and two aliases, value-free like everything
        # here. The scorer reads them where `kind: property` edges used to
        # be a ceiling.
        "attachments": [{"prop": a["prop"], "on": alias.get(a["entity"]),
                         "target": alias.get(a["target"])}
                        for a in vplan.attachments],
        # A list per column. On a polymorphic table one column serves every
        # bloc carrying the property, and the dict-of-one this used to be kept
        # whichever binding the loop reached last — the binding-replication
        # entry in `2026-08-20-negative-results.md` records the run whose own
        # report of itself became arbitrary that way. The scorer reads both
        # this shape and the archived runs' one-binding dict.
        "bindings": _bindings_block(vplan, alias),
    }


def _bindings_block(vplan, alias: dict) -> dict:
    out: dict[str, list[dict]] = {}
    for b in sorted(vplan.bindings, key=lambda b: (column_order(b["column"]),
                                                   bool(b.get("replica")))):
        entry = {"on": alias.get(b["entity"]), "prop": b["prop"],
                 "type": b["type_name"]}
        if b.get("replica"):
            entry["replica"] = True
        out.setdefault(b["column"], []).append(entry)
    return out


class _NoProp:
    type_name = "entity"


_NOPROP = _NoProp()


class Tally:
    """Everything `summarise` reads off a source's output, folded as it goes.

    The lists were the problem: `execute` returned every statement and reject,
    `run_source` held both until written, and `summarise` walked them again, so
    peak memory was proportional to a source's output rather than to its widest
    row. Every figure here is a counter or a sum.

    `entities` is deliberately NOT here — one dict per distinct id is still
    held, and `execute_into` says why.
    """

    __slots__ = ("entities", "instances", "statements", "properties",
                 "emitted", "emitted_claims", "unfalsifiable_statements",
                 "of_statements", "rejects", "_type_names")

    def __init__(self) -> None:
        self.entities: Counter = Counter()
        self.instances: Counter = Counter()
        self.statements = 0
        self.properties: Counter = Counter()
        self.emitted: Counter = Counter()
        # By claim, not only by column. `(column_id, plan_entity, prop)` is
        # what a statement carries and what a claim row is attributed by;
        # per-column alone made fan-out indistinguishable from loss, and
        # per-(column, schema) merged two same-schema declarations into one row
        # where opposite residuals could cancel (follow-up review P1).
        self.emitted_claims: Counter = Counter()
        self.unfalsifiable_statements = 0
        self.of_statements = 0
        self.rejects = RejectTally()
        # (schema, prop) -> type name. The question `add_statement` asks the
        # catalogue depends on nothing else, and it asked it once per
        # STATEMENT — an f-string and a dict walk per emitted value, millions
        # of them on a corpus. One tally is folded with one catalogue, which
        # is what makes the answer cacheable here.
        self._type_names: dict[tuple[str, str], str] = {}

    def add_entity(self, entity: dict) -> None:
        self.entities[entity["schema"]] += 1
        # Per declaration, beside per schema: the schema census cannot tell a
        # plan that declared one entity per kind of row from one that declared
        # five and built each from every row.
        if entity.get("plan_key"):
            self.instances[entity["plan_key"]] += 1

    def add_statement(self, statement, cat=None) -> None:
        """Fold one statement. `cat=None` folds everything but the
        unfalsifiable share, which is the only figure here that needs the
        ontology — see `_fold_output`."""
        self.statements += 1
        self.properties[statement.prop] += 1
        self.emitted[statement.column_id] += 1
        self.emitted_claims[(statement.column_id, statement.plan_entity,
                             statement.prop)] += 1
        if cat is None:
            return
        key = (statement.schema, statement.prop)
        type_name = self._type_names.get(key)
        if type_name is None:
            info = cat.prop(f"{statement.schema}:{statement.prop}") or _NOPROP
            type_name = self._type_names[key] = info.type_name
        if type_name in UNFALSIFIABLE_TYPES:
            self.unfalsifiable_statements += 1
        # Edge references are excluded from the denominator too, so the share
        # is over the statements the question applies to.
        if type_name != "entity":
            self.of_statements += 1

    def add_reject(self, reject: dict) -> None:
        self.rejects.add(reject)

    @classmethod
    def of(cls, entities, statements, rejects, cat) -> "Tally":
        """Fold materialized lists, for the compatibility path."""
        tally = cls()
        for entity in entities:
            tally.add_entity(entity)
        for statement in statements:
            tally.add_statement(statement, cat)
        for reject in rejects:
            tally.add_reject(reject)
        return tally


def _evidence_subject(frame, vplan, cat) -> str | None:
    """What `validate` read as the row's subject — the declared one when a
    declared Thing is related to it, else the bound Thing whose key
    identifies rows, the count breaking ties (`plan.validate.effective_subject`,
    read off the frame here) — and None when nothing is bound. A first form
    read the key alone over every bound thing, edges included (`work-p4`): the
    aircraft's Identification outranked its Airplane, the enforcement Debt its
    debtor, a deputy's UserAccount the deputy, and a keyless RealEstate lost to
    its holder."""
    from ftmap.plan.validate import effective_subject
    if not vplan.bindings:
        return None
    return effective_subject(vplan.subject, vplan.entities, vplan.bindings, cat, frame=frame)


def summarise(frame, vplan, entities, statements, rejects, cat, cfg,
              extra: dict, declined: str | None = None) -> dict:
    """The list-taking form, kept for focused tests and direct callers.

    `summarise_tally` is what the pipeline uses; this folds the lists and calls
    it, so the two cannot describe a source differently.
    """
    return summarise_tally(frame, vplan,
                           Tally.of(entities, statements, rejects, cat),
                           cat, cfg, extra, declined=declined)


def summarise_tally(frame, vplan, tally: "Tally", cat, cfg,
                    extra: dict, declined: str | None = None,
                    evidence: dict | None = None) -> dict:
    verdicts = Counter(d.verdict for d in vplan.decisions)
    mapped = {b["column"] for b in vplan.bindings}
    cov, claims = ledgers(frame, vplan, tally, evidence)
    return {
        **extra,
        "coverage_schema": COVERAGE_SCHEMA,
        # Why this source produced nothing, when it produced nothing, else
        # `None`. Set only by `plan/compile.unmappable_reason`: a plan with no
        # surviving entity compiles to a mapping followthemoney refuses, so the
        # source is declined before compiling instead of raising out of
        # `execute` and taking its columns out of the corpus totals.
        #
        # A source-level fact, deliberately not a fifth `STATUSES` entry. Every
        # column of a declined source already has a true answer to "what became
        # of this column" — declined with a reason (`unmapped`), or its binding
        # did not survive (`dropped`) — and stamping a source-level verdict over
        # those would lose the distinction between an honest abstention and a
        # lost column.
        "declined": declined,
        "source": {
            "id": frame.source_id,
            "sheet": frame.sheet,
            "sha256": frame.sha256,
            "records": len(frame.rows),
            "header_row": frame.header_row,
            "label_row": frame.label_row,
            "filled_from_merges": frame.filled_cells,
            "repairs": list(frame.repairs),
            # See `io.tabular.Grid.hidden`. A published table and a workbook's
            # internal scratch space read identically without it.
            "hidden": frame.hidden,
        },
        "furniture": dict(Counter(f.kind for f in frame.furniture)),
        "columns": {
            "total": len(frame.columns),
            "mapped": len(mapped),
            "unmapped": len(frame.columns) - len(mapped),
            "verdicts": dict(verdicts),
        },
        # The subject as the evidence has it, not as the model declared it.
        # Measured on a real run: 4 of 5 sources reported subject "Audio" while
        # their entities were Person, Organization and Membership. Both are
        # reported, because the disagreement is itself informative.
        #
        # Entities and edges are both declared things a binding can target — a
        # Membership's `role` binds to the edge, not either endpoint — so
        # looking up `b["entity"]` in `vplan.entities` alone left every
        # edge-bound binding contributing `None`, and an edge-heavy source
        # could publish `"subject": null` with every binding resolved.
        #
        # The key before the count, as `validate._effective_subject` reads it
        # (`plan.keys.key_identification`): of the bound declared things, the
        # one whose key identifies rows best, the count breaking ties. The
        # enforcement register (`work-p3`) had the office at three bindings
        # over the debtor at two, and the office is not what the row is about.
        "subject": _evidence_subject(frame, vplan, cat),
        "subject_declared": vplan.subject,
        "entities": dict(tally.entities),
        "statements": tally.statements,
        "properties": dict(tally.properties),
        # How much of this output no evidence supports. Measured during the
        # Task 12 review: `Person.properties["name"] is
        # Address.properties["name"]` — one Property declared on Thing — so
        # binding `Address:name` to a column of first names passes both the
        # structural and the evidential check, each working correctly. No
        # automated stage can catch that class, so the share resting on
        # information-free types tells the analyst where to look instead of
        # implying the whole output was verified.
        "unfalsifiable": {
            "bindings": sum(1 for b in vplan.bindings
                            if b["type_name"] in UNFALSIFIABLE_TYPES),
            "of_bindings": len(vplan.bindings),
            "statements": tally.unfalsifiable_statements,
            "of_statements": tally.of_statements,
        },
        "rejects": tally.rejects.to_dict(),
        # Every column has to add up, and so does the source. See `coverage`
        # and `coverage_totals`: the per-column rows are where a loss is
        # attributable, the totals where a run that emitted nothing is
        # unmissable.
        "coverage": cov,
        # The claim ledger — see `ledgers`. Column ids, aliases, qnames, type
        # names and counts; `filters` are column ids, never the value a filter
        # selects on, which is a cell.
        "claims": claims,
        "coverage_totals": coverage_totals(cov, claims),
        # The graph, not just its census. See `structure`.
        "structure": structure(vplan, dict(tally.instances)),
        "config": cfg.as_manifest(),
    }
