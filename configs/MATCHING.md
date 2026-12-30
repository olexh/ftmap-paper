# Published column matchers

[Run the comparison](../REPRODUCING.md#published-column-matchers) · [View the results](../evidence/repeat/matching.json)

## Inputs

Use all 337 column positions in source order. Combine each header with its
secondary label if distinct, collapse whitespace and abstain on blanks.
Both matchers receive table and column names. Neither receives cell values,
reference roles, shortlists, keys or links.

The catalogue contains 426 bindable literal properties of concrete
FollowTheMoney schemas. List inherited properties once under the declaring
schema. Sort by qualified name and include English labels and available
Ukrainian translations. Every eligible column has an accepted target.

## COMA

Run [Valentine 1.1.1](https://github.com/delftdata/valentine) on two empty
tables with headers only. Match each source table against the catalogue.
Repeated headers within a table share a result.

- Use `use_schema=True`, `use_instances=False`, `delta=0.15`, `threshold=0` and `max_n=0`.
- Take the highest positive score. Break ties alphabetically by qualified name.
  Abstain if there is no positive score.
- Run once with bilingual labels and once with English labels only.

## One-to-many prompt

We adapted [Parciak et al. (TaDA 2024, section 2)](https://vldb.org/workshops/2024/proceedings/TaDA/TaDA.8.pdf).
Each request pairs a single header and its file and sheet names with the
entire bilingual catalogue and short property descriptions. The model ranks
positive matches. Only the first ID counts. An empty list, invalid first ID
or malformed response counts as abstention.

Use A’s local model with greedy decoding, no grammar and reasoning disabled.
Do not retry failed calls or tune thresholds on the references.

## Scoring

Compare the first choice with evaluator v6 on 215 property columns. Report
coverage, precision among assigned columns and abstentions. Count assignments
and errors separately on the other 122 positions.

For ftmap, take the first emitted property before consulting the reference.
Also score its declaring-schema form and report coverage with any accepted
binding. The comparison is descriptive. Only ftmap sees examples and produces
an executable mapping.
