# ftmap

ftmap maps CSV and Excel tables to [FollowTheMoney](https://followthemoney.tech/).
For example, when a table lists both a debtor and an enforcement officer,
the mapping specifies whose name each column contains. A local language model
proposes the mapping and rules check it before execution. Configuration E
uses rules alone.

This repository accompanies *Grammar-constrained planning with a local language model for
ontology-based integration of heterogeneous tabular data*.

## Check the results

From the repository root, run this with Python 3.13.

```sh
python3 tools/paper_results.py
```

The script checks the scores and 18 paired comparisons using the
[published decisions](evidence/repeat). It runs offline with the Python standard
library. Add `--json` for confidence intervals and detailed counts.

## Results on the development registers

Table 3 counts a column once if any assigned property matches the reference.
The full method (A) matched 72.6% of eligible columns and the model-free
method (E) matched 38.6%.

| Configuration | Columns / 215 | Roles / 62 | Relations / 41 | Row schemas / 19 |
|---|---:|---:|---:|---:|
| A · Full method | 156 | 56 | 30 | 15 |
| B · No decoding grammar | 137 | 50 | 19 | 16 |
| C · Property choice only | 137 | 49 | 24 | 15 |
| D · No optional refinement | 134 | 52 | 5 | 14 |
| E · Model-free | 83 | 24 | 4 | 9 |
| F · Model structure, heuristic binding | 93 | 49 | 24 | 14 |
| G · Heuristic structure, model binding | 104 | 30 | 8 | 9 |

Table 5 compares [column matchers](configs/MATCHING.md) using only the first
property. Under that rule A matches 156 columns and E matches 82.

When we withheld dictionary spellings that exactly matched the headers in each file,
A matched 139 columns and E matched 54. See the [sensitivity check](REPRODUCING.md#header-matches).

## Run the study

- [Run E without a model](REPRODUCING.md#environment) and [run the other six configurations](REPRODUCING.md#local-model).
- The [16 inputs](corpus-external/SOURCES.md) cover [19 sources](docs/measurements/etalon). Fifteen files are included. [Recreate the debtor sample locally](REPRODUCING.md#environment) before running the pipeline.
- [Download the three additional registers](REPRODUCING.md#additional-public-registers) for the separate pilot.

The registers contain personal data. Keep workspaces private. The [MIT license](LICENSE)
covers the authors’ software. See the [license scope](NOTICE.md) for exclusions.
