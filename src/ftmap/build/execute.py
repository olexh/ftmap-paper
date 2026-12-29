# src/ftmap/build/execute.py
"""Run the mapping and reconstruct where every asserted value came from.

The FtM mapping engine returns entities, not provenance: it does not say which
column produced which value. It does not have to, because the mapping itself
says so — one binding is one column — so provenance is reconstructed here by
reading the plan beside the record rather than by instrumenting the engine.

That reconstruction is only sound while a property binds to exactly ONE column,
which `plan/claims.py` makes true rather than hoped for: the gate declines a
second column claiming a property it has already given away, instead of leaving
`compile_mapping` to keep whichever binding it reached last. If multi-column
joins are ever added, this file has to change with them, or statements will
point at the first column of a join and quietly lie.

Edge properties (`member`, `organization`, ...) reference other entities rather
than cells, so they get a statement with no column and no raw value. Inventing
a cell address for them would make provenance untrustworthy exactly where a
reader most wants to check it.

The engine also refuses values, and used to refuse them in silence. A value
that survives the local canonicalizer can still fail followthemoney's own check
— the property's declared `format`, its type validator, or the per-type size
cap — and `PropertyMapping.map` returns exactly those values while
`EntityMapping.map` writes them to a module logger nothing here configures.
Measured on `ua_war_sanctions.targets.simple.csv`: a column of 5621 ids bound
to `Person:wikidataId` produced 396 statements and 183 local rejects, and the
remaining 5042 — OpenSanctions ids such as `NK-26WkuEefVYLmYk8aTHMC9E`, which
carry a digit and so canonicalize as `identifier` — left no statement, no
reject line and no log entry, while `summary.json` reported the binding as
accepted. `_Tap` turns that return value into a reject record, so the
per-column accounting in `emit.coverage` can close.
"""

from __future__ import annotations

import copy
import csv

from dataclasses import asdict, dataclass

from followthemoney import model as ftm_model
from followthemoney.mapping import QueryMapping
from followthemoney.mapping.property import PropertyMapping
from followthemoney.property import Property

from ftmap.build.emit import bound_evidence
from ftmap.io.frame import Frame
from ftmap.normalize.canonical import (MULTIVALUE_JOIN, MULTIVALUE_TYPES,
                                       VALUE_ALONE, canonicalize)
from ftmap.plan.claims import claim


@dataclass(frozen=True)
class Statement:
    """One asserted value, with where it came from.

    `value_raw` is the whole source cell, not a sub-part. When a cell holds
    several values of a multi-valued type (`name` and `address` included — see
    `MULTIVALUE_POLICY`) and the engine splits it, each statement carries the
    SAME `value_raw`: the cell genuinely is one cell holding both values, and
    pointing every statement at the whole of it is the honest provenance.
    """

    entity_id: str
    schema: str
    prop: str
    value: str
    value_raw: str | None
    file: str
    sheet: str
    column_id: str | None
    header: str | None
    row: int | None
    sha256: str
    run_id: str
    decided_by: str
    canonicalizer: str | None
    matchable: bool
    # Which declaration produced it — the plan key, the identity the entity
    # dicts carry. `(column, schema, prop)` cannot tell two same-schema
    # declarations apart, and the claim ledger keyed on it merged their rows,
    # where opposite residuals could cancel (2026-08-31 follow-up review P1).
    # Owner-only like the rest of `statements.csv`.
    plan_entity: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class _Tap:
    """One FtM `PropertyMapping`, wrapped so what the engine refuses is kept.

    The engine already knows: `PropertyMapping.map` RETURNS the values
    `EntityProxy.unsafe_add` would not take. Re-deriving the same verdict from
    outside would mean reimplementing `clean_text`, the property's declared
    `format` and the per-type size cap, going stale the first time any changed.

    `EntityMapping` reads only `prop`, `required` and `map` off the objects in
    its `properties` list, and `bind()` has run by the time a `QueryMapping` is
    constructed, so swapping the list contents afterwards is safe.
    `PropertyMapping` declares `__slots__`, hence a wrapper rather than an
    attribute set on the instance.
    """

    __slots__ = ("_inner", "column", "last", "split")

    def __init__(self, inner: PropertyMapping) -> None:
        self._inner = inner
        # One tap is one column, so a single ref is the whole provenance a
        # discard needs. `refs` is empty for an edge reference, leaving the
        # discard without a cell address rather than with a wrong one. A
        # mapping reading several columns never reaches a tap whole:
        # `_per_column` splits it first, one clone per column.
        self.column = inner.refs[0] if len(inner.refs) == 1 else None
        self.split = inner.split
        self.last: list[str] = []

    @property
    def prop(self) -> Property:
        return self._inner.prop

    @property
    def required(self) -> bool:
        return self._inner.required

    def map(self, proxy, record, entities) -> list[str]:
        discarded = self._inner.map(proxy, record, entities)
        # Deduped within the cell, because the emitted side is too:
        # `EntityProxy` keeps one copy of a repeated value and the statement
        # loop writes one statement per distinct value. Counting a repeated
        # discard twice here would make the two sides irreconcilable by
        # construction.
        self.last = list(dict.fromkeys(discarded))
        return discarded

    def offered(self, record: dict) -> list[str]:
        """The values this record puts in front of the engine for this column.

        The record IS the normalized CSV row, so this reads what the engine
        reads — it does not re-canonicalize and cannot disagree with what was
        written.
        """
        if self.column is None:
            return []
        raw = record.get(self.column)
        if raw is None or not str(raw).strip():
            return []
        parts = str(raw).split(self.split) if self.split else [str(raw)]
        return list(dict.fromkeys(p for p in parts if p))


def _discard_reason(prop: Property, value: str) -> str:
    """Why followthemoney refused a value.

    Value-free by construction: `RejectTally` publishes these strings in
    `summary.json`, so a reason may name the ontology's own vocabulary — a
    type, a declared format — and never the cell.
    """
    if prop.type.clean_text(value, format=prop.format) is not None:
        return ("this entity's values for the property outgrew the size "
                "followthemoney stores, so this one was dropped")
    if prop.format and prop.type.clean_text(value) is not None:
        return (f"not in the {prop.format} format this property is declared "
                f"to carry")
    return f"followthemoney's own {prop.type.name} validator rejects this value"


_NO_ENTITY = ("no entity was produced for this row, so every value on it was "
              "dropped")
_NO_SOURCE = ("the compiled mapping reads no column for this property, so "
              "nothing on this column was ever offered to the engine")


def _offered_raw(cell: str | None, type_name: str) -> list[str]:
    """The values a normalized cell puts in front of the engine, for a column
    the compiled mapping holds no `PropertyMapping` for."""
    if cell is None or not str(cell).strip():
        return []
    parts = (str(cell).split(MULTIVALUE_JOIN) if type_name in MULTIVALUE_TYPES
             else [str(cell)])
    return list(dict.fromkeys(p for p in parts if p))


def _reject(row, column, prop, value, reason, canonicalizer,
            entity=None) -> dict:
    # `entity` is the plan key of the declaration whose claim this refusal
    # belongs to — what lets `RejectTally.by_claim` attribute an engine
    # refusal to ONE claim when two same-schema declarations share a column
    # and a property. Owner-only, like everything else in `rejects.jsonl`.
    return {"row": row, "column": column, "prop": prop, "value": value,
            "reason": reason, "canonicalizer": canonicalizer,
            "stage": "emit", "entity": entity}


def _per_column(pm: PropertyMapping) -> list[PropertyMapping]:
    """One single-column mapping per column a property mapping reads.

    `compile_mapping` writes `columns: [c3, c4]` for a set-valued property
    two columns feed (see `plan/claims.py`), and `PropertyMapping.map`
    flattens every ref into one list before it splits and cleans — after
    which no value can be attributed back to its cell. Asked column by
    column the engine adds exactly the same values to the same proxy
    (`unsafe_add` is set-valued, and `required` is judged on the proxy, not
    on the ref), and each clone's discards belong to one column. A clone is
    a shallow copy with its own `refs`: `PropertyMapping` declares
    `__slots__`, and nothing else about it is per-column.
    """
    if len(pm.refs) <= 1:
        return [pm]
    out = []
    for ref in pm.refs:
        clone = copy.copy(pm)
        clone.refs = [ref]
        out.append(clone)
    return out


_QUOTES = str.maketrans("", "", "«»\"“”„'’`")


def _loose(text: str) -> str:
    """A value with the characters the engine's name cleaning drops taken
    out: quotes of every kind, case, and runs of whitespace."""
    return " ".join(text.translate(_QUOTES).casefold().split())


def _canon_values(result, type_name: str) -> set[str]:
    """Every canonical value one already-canonicalized cell yields, as
    `emit.coverage` counts them.

    Split out of `_cell_values` so the statement loop can canonicalize a cell
    ONCE: it needs both these values and the name of the canonicalizer that
    produced them, and it asked for the second by running the whole
    canonicalization again — twice per cell per (row, entity, property).
    """
    if not result.ok:
        return set()
    text = result.value or ""
    parts = (text.split(MULTIVALUE_JOIN) if type_name in MULTIVALUE_TYPES
             else [text])
    return {p for p in parts if p}


def _cell_values(raw, type_name, evidence) -> set[str]:
    """`_canon_values` from a raw cell.

    Empty when there is no cell or no accepted type: with nothing to compare
    against, nothing can be shown to have come from the cell, and the caller
    treats every value as derived rather than claiming an address it cannot
    support.
    """
    if raw is None or type_name is None:
        return set()
    return _canon_values(canonicalize(str(raw), type_name, evidence),
                         type_name)


def execute(mapping: dict, vplan, frame: Frame, cat, run_id: str,
            decided_by: dict[str, str]) -> tuple[list[dict], list[Statement], list[dict]]:
    """The collecting form: everything in three lists.

    A compatibility wrapper, not the production path. Focused tests and direct
    callers want a fixture's statements in hand; a source of a million rows
    does not, and holding its output to write it was the defect `execute_into`
    exists to remove.
    """
    statements: list[Statement] = []
    rejects: list[dict] = []
    entities = execute_into(mapping, vplan, frame, cat, run_id, decided_by,
                            on_statement=statements.append,
                            on_reject=rejects.append)
    return entities, statements, rejects


def execute_into(mapping: dict, vplan, frame: Frame, cat, run_id: str,
                 decided_by: dict[str, str], *, on_statement, on_reject,
                 on_entity=None, evidence: dict | None = None) -> list[dict]:
    """One source through the engine, with statements and rejects handed out.

    The two unbounded things go to sinks: a statement per emitted value and a
    reject per refused one are both proportional to the source, and both were
    accumulated in a list until the source was done, so peak memory was the
    output rather than the widest row.

    The entities are not, deliberately. Two rows mapping to one id must merge
    into one entity (the MERGE comment below), so one dict per DISTINCT id is
    still held — bounded by the entity count rather than the row count, and
    whether that is small enough is a measurement: see
    `docs/measurements/2026-08-25-scale-ceilings.md` §3 and the plan's deferred
    disk-backed merge.

    `on_entity` is called once per DISTINCT entity, at the moment it is first
    seen — before any later row merges into it. A caller that wants the merged
    form takes the returned list; a caller that only wants a count can take the
    callback and never hold one.

    `evidence` is `emit.bound_evidence(frame, vplan)`, derived here when the
    caller has not already paid for it. The pipeline has: the same dict is what
    `normalize_frame` wrote the deliverable with and what the ledgers count
    against, and each stage used to rebuild it from the frame.
    """

    # The provenance the engine itself does not keep: entity plan key +
    # property name -> the column(s) and value type that produced it. Usually
    # one column; a set-valued property two columns feed (`plan/claims.py`)
    # lists both, and the statement loop below asks each cell which values
    # it gave.
    prop_columns: dict[tuple[str, str], list[str]] = {}
    prop_type: dict[tuple[str, str], str] = {}
    # The name the plan used, not the one the ontology declares the property
    # under. FtM's `Property.qname` names the schema a property is DECLARED on —
    # `wikidataId` is declared on Thing — so a reject taken off the engine said
    # `Thing:wikidataId` for a binding every other artefact calls
    # `Person:wikidataId`, and the two stages' reject lines could not be joined.
    prop_qname: dict[tuple[str, str], str] = {}
    for b in vplan.bindings:
        key = claim(b)
        cols = prop_columns.setdefault(key, [])
        if b["column"] not in cols:
            cols.append(b["column"])
        prop_type[key] = b["type_name"]
        prop_qname[key] = b["prop"]

    headers = {c.id: c.header for c in frame.columns}
    col_index = {c.id: c.index for c in frame.columns}
    # Bound columns only, and once each: the statement loop below re-reads a
    # source cell to record WHICH canonicalizer produced its value, and a
    # canonicalizer that reads the column must be asked the same way here as it
    # was in `normalize_frame`. Deriving it inside the row loop would be a pass
    # over the frame per statement — and deriving it here, when the caller has
    # one already, is a pass over the frame per stage.
    col_evidence = (bound_evidence(frame, vplan) if evidence is None
                    else evidence)
    # The source row's ORDINAL, not a second copy of the row list keyed by its
    # grid index. `frame.rows` is already indexed the way `frame.row_index`
    # numbers it.
    row_ordinal = {grid: i for i, grid in enumerate(frame.row_index)}

    # A bound column the compiled mapping never reads still has to account for
    # itself. Two bindings naming one (entity, property) used to collapse into a
    # single source in `compile_mapping`, leaving the losing column with values,
    # no statements and nothing to say why; `plan/claims.py` settles that at the
    # gate. What remains is a binding whose entity SOME query holds but whose
    # column no tap reads; an entity in no query at all is swept after the loop.

    entities: list[dict] = []
    seen: dict[str, dict] = {}

    # One query, or several. `compile_queries` writes one per filtered kind of
    # row — the only way FollowTheMoney can express "this entity is built from
    # THESE rows", since `filters` live on the source a query reads. Every
    # query reads the same normalized CSV and they share `seen`, so an entity
    # two queries both produce is one entity: the id is the identity.
    queries = mapping if isinstance(mapping, list) else [mapping]
    for query in queries:
        qm = QueryMapping(ftm_model, query, key_prefix=frame.source_id)

        # Wrap every property mapping before the first record, so no value can
        # be discarded before the tap is in place.
        for em in qm.entities:
            em.properties = [_Tap(one) for pm in em.properties
                             for one in _per_column(pm)]
        # Asked of this query, not of the plan. `_NO_SOURCE` means "the compiled
        # mapping reads no column for this property" — true of a binding no
        # query reads, false of one another query reads. Scoped to
        # `vplan.bindings`, every query reported every OTHER query's columns as
        # read by nothing, once per row: the value was emitted in its own row
        # and rejected here, driving the accounting negative.
        #
        # Per (entity, property), not per column. Asked per column, a binding
        # whose source `compile_mapping`'s per-name property dict displaced
        # looked read whenever ANY tap of the query touched its column: on OFAC
        # the Sanction's tap on `c0` masked the Person's displaced `c0 ->
        # idNumber` and 7 456 values vanished with no reject. The gate now
        # forbids that duplicate (`validate`'s replication guard), and this asks
        # the exact question, so a future displacement is voiced.
        reads: dict[tuple[str, str], set[str]] = {}
        for em in qm.entities:
            for tap in em.properties:
                if tap.column is not None:
                    reads.setdefault((em.name, tap.prop.name), set()).add(
                        tap.column)
        own = set(query.get("entities") or {})
        untapped = [b for b in vplan.bindings
                    if b["entity"] in own
                    and b["column"] not in reads.get(claim(b), ())]

        for record in qm.source.records:
            row = int(record.get("_row", -1))
            mapped = qm.map(record)

            # What the engine threw away, read off the taps for this record.
            # Every tap's `map` runs once per record — `QueryMapping.map` walks
            # every entity and `EntityMapping.map` every property — so `last` is
            # this record's answer and no other's.
            for em in qm.entities:
                dropped_entity = em.name not in mapped
                for tap in em.properties:
                    if tap.column is None:
                        continue
                    qname = prop_qname.get((em.name, tap.prop.name), tap.prop.qname)
                    for value in tap.last:
                        on_reject(_reject(row, tap.column, qname, value,
                                          _discard_reason(tap.prop, value),
                                          "followthemoney", entity=em.name))
                    if not dropped_entity:
                        continue
                    refused = set(tap.last)
                    for value in tap.offered(record):
                        if value in refused:
                            continue
                        on_reject(_reject(row, tap.column, qname, value,
                                          _NO_ENTITY, "followthemoney",
                                          entity=em.name))
            for b in untapped:
                # Read the normalized row, not the source cell: a cell the
                # canonicalizer rejected is empty here and already has its own
                # line in `rejects.jsonl`, so this cannot report it twice.
                for value in _offered_raw(record.get(b["column"]), b["type_name"]):
                    on_reject(_reject(row, b["column"], b["prop"], value,
                                      _NO_SOURCE, "mapping",
                                      entity=b["entity"]))

            for entity_key, proxy in mapped.items():
                data = proxy.to_dict()
                if proxy.id not in seen:
                    # Sorted, because the output must be byte-identical between
                    # runs: FtM's `EntityProxy.get_type_values` builds a bare
                    # `set()`, so a multi-valued property's order depends on
                    # Python's per-process string hash seed — measured on a
                    # five-source run, 1 entity of 688 had its `namesMentioned`
                    # reordered between two identical runs. Values are an
                    # unordered set in the ontology, so sorting loses nothing.
                    # `plan_key` says which declaration produced it:
                    # `summary.json` counted entities by SCHEMA, so a plan
                    # declaring two entities of one schema read exactly like a
                    # plan that got it right. An id belongs to one plan key by
                    # construction, since `compile_mapping` mixes it into the
                    # hash as FtM's `key_literal`.
                    entity = {"id": data["id"], "schema": data["schema"],
                              "plan_key": entity_key,
                              "properties": {k: sorted(set(v)) for k, v in
                                            (data.get("properties") or {}).items()}}
                    entities.append(entity)
                    seen[proxy.id] = entity
                    if on_entity is not None:
                        on_entity(entity)
                else:
                    # Merge, do not skip. Two rows mapping to one id is what
                    # declaring `keys` is for, and an earlier version kept only
                    # the first row's snapshot: an organization named on row 1
                    # and given its website on row 2 lost the website from
                    # `entities.ftm.json` while `statements.csv` kept it — the
                    # deliverable degrading precisely when dedup succeeded.
                    merged = seen[proxy.id]["properties"]
                    for prop, values in (data.get("properties") or {}).items():
                        merged[prop] = sorted(set(merged.get(prop, [])) | set(values))
                for prop, values in (data.get("properties") or {}).items():
                    columns = prop_columns.get((entity_key, prop)) or []
                    type_name = prop_type.get((entity_key, prop))
                    info = cat.prop(f"{data['schema']}:{prop}")
                    matchable = bool(info.matchable) if info else False
                    # Which of these values each cell actually produced. Every
                    # value of a property used to inherit the column bound to
                    # that property, whether or not it came from there:
                    # FollowTheMoney fills some properties ITSELF — an edge's
                    # `namesMentioned` is derived from its endpoints' captions —
                    # and those derived values were stamped with a cell address,
                    # a header and a row number they had nothing to do with.
                    # Measured on the aircraft register: one Ownership edge
                    # carried two `namesMentioned` statements, both claiming
                    # column c8 row 6, one holding the operator's value from
                    # c10; the column also reported `emitted 1744` against
                    # `values 872` and drove the run's `unaccounted` negative.
                    #
                    # A derived value keeps its entity, schema, property and
                    # value and loses the cell address it never had — the same
                    # treatment edge ENDPOINTS get.
                    #
                    # Per cell when a property has several: a set-valued
                    # property two columns feed (`plan/claims.py`) holds one
                    # copy of a value both offered, and that value gets one
                    # statement PER CELL that offered it, because the claim
                    # ledger reconciles each column against its own rows.
                    raws: dict[str, object] = {}
                    from_cell: dict[str, set[str]] = {}
                    who: dict[str, str | None] = {}
                    ordinal = row_ordinal.get(row)
                    if ordinal is not None:
                        cells = frame.rows[ordinal]
                        for column in columns:
                            j = col_index.get(column)
                            if j is None or j >= len(cells):
                                continue
                            raw = cells[j]
                            if raw is None:
                                continue
                            raws[column] = raw
                            if type_name is None:
                                from_cell[column] = set()
                                who[column] = None
                                continue
                            # Once per cell. The values and the name of the
                            # canonicalizer that produced them are two fields
                            # of one answer, and this asked for them by
                            # canonicalizing the same cell twice.
                            result = canonicalize(
                                str(raw), type_name,
                                col_evidence.get(column, VALUE_ALONE))
                            from_cell[column] = _canon_values(result,
                                                              type_name)
                            who[column] = result.canonicalizer
                    offered_by_cells: set[str] = set()
                    for given in from_cell.values():
                        offered_by_cells |= given
                    # Only when the property holds more than the cells could
                    # give. An earlier form compared every stored value against
                    # our canonical reading and stripped the address whenever
                    # they differed, which punished the engine for normalising:
                    # `Vessel:imoNumber` declares an `imo` format and
                    # followthemoney rewrites the value as it stores it, so
                    # 1 310 genuine values stopped matching and the column
                    # reported `emitted 0`. A property carrying MORE values than
                    # its cells offered is the only case where an address is
                    # certainly invented; when the counts agree the cell is the
                    # source whatever the engine did to the string.
                    extra = len(set(values)) > max(len(offered_by_cells), 1)
                    # Two passes. First every value that a cell demonstrably
                    # produced — exactly, or loosely once the engine's name
                    # cleaning is allowed for — takes that cell (every such
                    # cell: a value two cells offered gets a statement per
                    # cell, since each claim reconciles against its own rows).
                    # Only then are the values no cell can be shown to have
                    # produced handed out, and they go to the cells whose
                    # offered parts are still unaccounted for, in column order.
                    #
                    # The single pass this replaces handed such a value to the
                    # FIRST column holding anything. The lease register under
                    # the no-model arms (2026-09-11): two address columns on
                    # one entity, and on one row the engine collapsed an empty
                    # component in the second cell's value («, ,» to «,»), so
                    # neither the exact nor the loose match found it, and it
                    # went to the first column — over-emission 1 there,
                    # shortfall 1 on the second, the source total closing and
                    # the ledger invalid. The cell whose part is still
                    # unclaimed is the one that produced it; that is what the
                    # counts say, and the counts are all the engine leaves.
                    remaining = {c: len(from_cell.get(c, ())) for c in columns}
                    matched: dict[str, list[str]] = {}
                    # Pass one: exact matches, every cell that holds the value
                    # as canonicalized. Each consumes that cell's part.
                    for value in sorted(set(values)):
                        sources = [c for c in columns
                                   if str(value) in from_cell.get(c, ())]
                        matched[str(value)] = sources
                        for c in sources:
                            remaining[c] -= 1
                    # Pass two: the engine rewrote it, and the cell it came
                    # from is the one that reads the same loosely. On the MPs
                    # table (`work-c3b`) four columns fed `Person:name`;
                    # followthemoney stored the `old_post` cell
                    # «"Фітнес-центр"» without its quotes, our canonical kept
                    # them, no column matched, and the fallback below handed
                    # the statement to the FIRST column holding anything — the
                    # full name — which then over-emitted by one while
                    # `old_post` fell short by one. Quotes, case and spacing
                    # are what the engine's name cleaning changes.
                    #
                    # Only cells with an unconsumed part. The ship register's
                    # `ДРСУ 2020` under the no-model arms (2026-09-11): six
                    # columns feeding `Vessel:name`, and on one row the engine
                    # stored one cell's value as canonicalized and another
                    # cell's stripped of its quotes; the stripped one matched
                    # no cell exactly and both loosely, and the loose pass
                    # credited the cell whose only part the exact pass had
                    # already taken — over-emission 1, the ledger invalid.
                    # A value that matched exactly may still ALSO be a second
                    # cell's part read loosely, so this pass visits every
                    # value; a value with no exact source and every loose
                    # source spent keeps all its loose sources, which is the
                    # older reading and the honest one when the counts do not
                    # add up.
                    # Values with no exact source go first: they NEED a cell,
                    # and a value that already has one may only add a second
                    # from what is left.
                    unplaced: list[str] = []
                    ordered = sorted(set(values), key=lambda v: (bool(matched[str(v)]), str(v)))
                    for value in ordered:
                        value = str(value)
                        loose = _loose(value)
                        loose_all = [c for c in columns
                                     if c not in matched[value]
                                     and any(_loose(v) == loose
                                             for v in from_cell.get(c, ()))]
                        spare = [c for c in loose_all if remaining.get(c, 0) > 0]
                        if not spare and not matched[value]:
                            spare = loose_all
                        for c in spare:
                            matched[value].append(c)
                            remaining[c] -= 1
                        if not matched[value]:
                            unplaced.append(value)
                    placed: dict[str, list[str]] = {v: s for v, s in matched.items() if s}
                    for value in unplaced:
                        if columns and not extra:
                            # The engine rewrote it beyond recognition. The
                            # cell that produced it is one whose offered parts
                            # the matched values have not used up; failing
                            # that, the first cell that held anything.
                            src = next((c for c in columns if remaining.get(c, 0) > 0),
                                       None)
                            if src is None:
                                src = next((c for c in columns if c in raws),
                                           columns[0])
                            else:
                                remaining[src] -= 1
                            placed[value] = [src]
                        else:
                            placed[value] = []
                    for value in sorted(placed):
                        sources = placed[value]
                        for src_col in sources or [None]:
                            raw = raws.get(src_col) if src_col else None
                            on_statement(Statement(
                                entity_id=proxy.id,
                                schema=data["schema"],
                                prop=prop,
                                value=str(value),
                                value_raw=(None if src_col is None or raw is None
                                           else str(raw)),
                                file=frame.path,
                                sheet=frame.sheet,
                                column_id=src_col,
                                header=headers.get(src_col) if src_col else None,
                                row=None if src_col is None else row,
                                sha256=frame.sha256,
                                run_id=run_id,
                                decided_by=(decided_by.get(src_col, "rule")
                                            if src_col else "rule"),
                                # The canonicalizer belongs to the cell, and a
                                # derived value has none. `who` is computed from
                                # the bound column's raw text, so stamping it on
                                # a value derived from an endpoint caption names
                                # a function that processed a DIFFERENT column.
                                # `statements.csv` publishes this, so an auditor
                                # asking which canonicalizer produced a value
                                # was being answered about a cell that never
                                # fed it.
                                canonicalizer=(None if src_col is None
                                               else who.get(src_col)),
                                matchable=matchable,
                                plan_entity=entity_key,
                            ))

    # The backstop the per-query scope cannot cover. `own` above is required —
    # without it every query rejected every OTHER query's columns once per row
    # and drove `unaccounted` negative — but it also means a binding whose
    # entity appears in NO query writes nothing. That is the hand-edited or
    # replayed mapping this path exists for: an entity block deleted from the
    # document leaves its bindings matching no query, its values falling into
    # `unaccounted` bare with no reject line. Swept here over every row.
    every_own = {k for query in queries for k in (query.get("entities") or {})}
    orphaned = [b for b in vplan.bindings if b["entity"] not in every_own]
    if orphaned:
        # The normalized rows, unfiltered — the same file every query reads;
        # the untapped comment above says why not the source cell.
        path = queries[0]["csv_url"].removeprefix("file://")
        with open(path, encoding="utf-8", newline="") as fh:
            for record in csv.DictReader(fh):
                row = int(record.get("_row", -1))
                for b in orphaned:
                    for value in _offered_raw(record.get(b["column"]),
                                              b["type_name"]):
                        on_reject(_reject(row, b["column"], b["prop"], value,
                                          _NO_SOURCE, "mapping",
                                          entity=b["entity"]))

    return entities
