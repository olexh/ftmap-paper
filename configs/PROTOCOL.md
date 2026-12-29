# Revision experiment, specified before the new model runs

The original published measures and the September warm-cache ablations are historical results. The following is an independent repeat. It uses one deployment and one sequence of fresh workspaces, never mixing the old and new generations. All variants retain the validator and all mandatory checks.

| ID | Structure | Binding | Generation and dependence |
|---|---|---|---|
| A | Model | Model | All stages cold, grammar on. |
| B | Model | Model | All stages cold, no schema at decode time. The prompt includes format hints. Free JSON is pruned and may fail. |
| C | A | Property only | Reuse A structure, splits and edges. Recompute binding and repair. Collapse pairs by local property name and take the first compatible participant. |
| D | A | A | Reuse A through the initial binding, disable optional refinement rules. Recompute repair when needed. Earlier rules and validation remain active. |
| E | Heuristic | Heuristic | No generation or cache. |
| F | A | Heuristic | Reuse A structure, splits and edges. No model binding or repair. |
| G | Heuristic | Model | No upstream model. Generate binding and repair from a fresh cache. |

Do not confuse these IDs with those of the September harness. In particular F corresponds to its heuristic binder B, and B corresponds to its free-generation G. E is deterministic and may run before the server starts. Do not regenerate a valid trial to obtain better scores. Keep unsuccessful attempts and distinguish infrastructure failures from method failures. Use the same 16 public file hashes, 19 gold documents and evaluator v6. Store all generated files locally. Never distribute raw workspaces or model inputs.

## Tests and denominators

Freeze the source + item keys in the gold documents. A predicted item is a success under evaluator v6 on a property-bearing column, a producible entity or a producible edge. Errors, missing items and all items of a failed source count as zero. Tables retain all 215 columns, 62 roles, 41 relations and 19 row schemata. Tabulate extra outputs and the 122 non-property columns separately. Also report the A versus B comparison on their common completed sources, showing exactly what was excluded. If both succeed throughout, the common set is the full set. Any September common-source analysis uses the original reported failure and remains separate.

Compare A against each of B, C, D, E, F and G on the three prespecified layers using two-sided exact McNemar tests. Apply Holm correction across these 18 comparisons. Use the same family separately for the exact sign flips that swap all rows in a source, and the more conservative units that keep sheets from one file together. Report unadjusted and adjusted values with both discordant counts. Wilson intervals are descriptive because the items are clustered and the files were used during development. The structure-by-binder comparisons are comparisons of policies, including the repair step. Report conditional counts by availability, and on common supports, without treating them as causal effects.

## Additional analyses

* Evaluate candidate availability at 12, 24, and 48 candidates on the same frozen A structure. Verify that the 24-candidate lists and offered pairs are reproduced. This measures availability, not the accuracy of a new model run.
* For published matchers fix the task and catalogue before scoring. Score a single top choice, including abstention, across all 337 input columns. Report separately coverage on 215 property columns, precision among those bound, and assignments on 122 other columns. Avoid supplying the gold participant or a gold shortlist.
* A new-source pilot, if possible, uses a separate selection protocol and independently frozen annotations before any predictions on those sources. Never retune on pilot results.
