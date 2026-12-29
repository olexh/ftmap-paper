# The etalon format

An etalon records the reference answers for one source. One annotator prepared
the 19 development references. All configurations use the same answers.
There was no independent second annotation. The three [pilot references](../../../evidence/pilot/reference/)
were fixed before either pilot run and remain provisional. Section 3.5 of
the paper describes the annotation and checking procedure.

The evaluator in `src/ftmap/etalon/` checks and scores four layers.

| layer | question |
|---|---|
| `subject` | what schema is one row of this table? |
| `entities` | what entities does a row produce, and what is each keyed on? |
| `edges` | what connects to what? |
| `columns` | which property does each column carry? |

## The file

Use one YAML document per source, named `<source>.etalon.yaml`. This
minimal example shows the format. Replace the illustrative path and digest
with those of the actual file before scoring.

```yaml
etalon: 2

source:
  path: example/courts.csv
  sha256: "<file SHA-256>"
  sheet: ""

subject:
  answer: PublicBody
  accept: [Organization, LegalEntity]
  why: One row is one permanent state judicial body.

entities:
  - key: court
    schema: PublicBody
    accept: [Organization, LegalEntity]
    keys: [c0]
    why: The court code identifies the institution.

edges: []

columns:
  - id: c0
    header: court_code
    role: key+property
    answer: PublicBody:registrationNumber
    accept: []
    accept_decline: false
    why: The join key, and a real identifier issued by a state register.
```

The scorer matches a source by SHA-256 and worksheet. The path helps readers
identify the source. The top-level keys are `etalon`, `source`, `subject`,
`columns`, `entities` and `edges`. An explicit `edges: []` records a source
without edges. The loader rejects a missing `edges` field.

For columns, `accept` lists additional defensible properties. An empty
prediction allowed by `accept_decline: true` does not count as a covered
property. If a column has several bindings the evaluator takes the best
verdict and counts additional wrong claims separately. Column coverage
does not check the identity of the participant receiving a property.

## `role`

| role | meaning |
|---|---|
| `property` | carries a value that belongs on a property |
| `key` | identifies a participant. A binding is defensible if the column is also used as a key or the property is allowed by `accept_binding` |
| `key+property` | is both a key and a fact. Using it only as a key is `KEY-ONLY` |
| `unmappable` | real content no declared schema can hold |
| `not-data` | a row ordinal, an export artefact, a spacer |

## Edges

`kind: link` is a link entity (`Ownership`, `Membership`, `ContractAward`)
with its own source and target. `kind: property` is an entity-typed property
(`Contract:authority`). Evaluator 6 scores both kinds. An edge is excluded
as `EDGE-UNPRODUCIBLE` if an endpoint is marked `producible: false`
in the reference. A missing prediction is a failure on an eligible edge.
The 19 public etalons contain 44 edge records. The scored set comprises
30 links and 11 entity-valued properties. The other three have an
unproducible endpoint. An acceptable schema still requires the right endpoints.

## What the loader refuses

* A property the schema does not carry (`Vehicle:serialNumber`).
* An answer no declared entity could hold.
* A `key` or `key+property` column no entity keys on.
* A producible entity without `keys`. Use `keys: []` for row ordinal.
* A relation FollowTheMoney does not declare.
* An edge endpoint out of range, or a `kind: property` edge whose `prop` is
  not entity-typed.
* A missing `sha256`.

## Verdicts

* **Columns**: `AGREE`, `BOTH-DEFENSIBLE`, `PIPELINE-WRONG`, `KEY-ONLY`,
  `MISSED`, `STRETCHED`. `AGREE` covers one property under two schema
  spellings when one schema descends from the other; `PublicBody:name` and
  `CourtCase:name` stay a disagreement.
* **Subject**: `SUBJECT-AGREE`, `SUBJECT-ACCEPTABLE`, `SUBJECT-WRONG`.
* **Entities** include `ENTITY-AGREE`, `ENTITY-GENERALISED`,
  `ENTITY-MISSING`, `ENTITY-EMPTY`, `ENTITY-EXTRA` and `ENTITY-UNPRODUCIBLE`.
  Each producible reference role takes at most one unused compatible object.
  The ordering considers the row selector, overlap with the expected columns,
  exact schema, key overlap and proposal order. A paired object without a
  bound property receives the empty verdict and no recovery credit.
* **Keys** include `KEYS-AGREE`, `KEYS-EMPTY`, `KEYS-DIFFER` and
  `KEYS-NONE-EMITTED`. The denominator for agreement is the recovered roles.
* **Edges**: `EDGE-AGREE`, `EDGE-ACCEPTABLE`, `EDGE-ENDPOINTS-WRONG`,
  `EDGE-MISSING`, `EDGE-EXTRA`, `EDGE-UNPRODUCIBLE`.

`ETALON-WRONG` is never issued: a comparison cannot find its reference at
fault.

## Running it

```bash
ftmap etalon docs/measurements/etalon --out work
```

A single `.etalon.yaml` may be given instead of a directory; `--json` prints
totals. The scorer uses the workspace index to find the committed
`summary.json` for the reference file and worksheet. Use the filtered
per-item exports described in [REPRODUCING.md](../../../REPRODUCING.md)
when sharing results. Keep the original workspaces private.
