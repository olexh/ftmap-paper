# The etalon format

An etalon is the reference annotation for one CSV file or worksheet. One
annotator prepared the 19 development references. All configurations use the
same answers. There was no independent second annotation. The separate
[pilot references](../../../evidence/pilot/reference) were fixed before
either run and remain provisional. See section 3.5 of the paper.

## The file

Save one `<source>.etalon.yaml` per source. The evaluator matches the file
by SHA-256 and worksheet name. Use an empty sheet name for CSV. Replace
the path and digest in this example before scoring.

```yaml
etalon: 2

source:
  path: example/courts.csv
  sha256: "<file SHA-256>"
  sheet: ""

subject:
  answer: PublicBody
  accept: [Organization, LegalEntity]
  why: Each row describes one court.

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
    why: The code also serves as a public registration number.
```

`subject` describes a row. List its participants in `entities` and their
relationships in `edges`. Give each producible entity a key. Use `keys: []`
for row order and `edges: []` for a source without relationships.

## Column roles

| `role` | Meaning |
|---|---|
| `property` | A fact about a participant |
| `key` | Identifies a participant |
| `key+property` | Both an identifier and a fact |
| `unmappable` | A value outside the declared schemas |
| `not-data` | A row number, spacer or export artefact |

Only `property` and `key+property` enter the coverage denominator. List
alternative answers in `accept`. For a key, a property assignment is
defensible if the column is also used as a key or `accept_binding` allows it.

## Scoring

- **Columns.** Count each column once using its best binding. Count extra
  wrong claims separately. An allowed abstention (`accept_decline: true`)
  or a key alone earns no property credit. This score ignores who receives
  the property.
- **Entities.** Match each role to at most one unused compatible object.
  Ties depend on row selection, column overlap, schema, keys and proposal
  order. An object without a bound property earns no credit. Evaluate keys
  on recovered roles.
- **Edges.** A relationship can be a link entity (`kind: link`) or an
  entity-valued property (`kind: property`). Both endpoints must match.
  Three of 44 references have an endpoint marked `producible: false`.
  The remaining 30 links and 11 properties count toward the score.

See the [loader](../../../src/ftmap/etalon/document.py) for validation and
the [evaluator](../../../src/ftmap/etalon/score.py) for verdicts.

## Running it

After [running E](../../../REPRODUCING.md#environment), score all 19 sources
from the repository root.

```sh
ftmap etalon docs/measurements/etalon --out "$work/work-E"
```

Pass a single `.etalon.yaml` to score one source. Add `--json` for totals.
