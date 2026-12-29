# ftmap

ftmap compiles tables into [FollowTheMoney](https://followthemoney.tech/) mappings. For example, a debtor and an enforcement officer can both have a name. The mapping must say which person each column describes. A local model proposes roles and properties, and deterministic code validates and executes the plan. A model-free configuration uses heuristics throughout.

This repository accompanies *Grammar-constrained planning with a local language model for ontology-based integration of heterogeneous tabular data*.

[Reproduce the experiments](REPRODUCING.md) · [Configurations](REPRODUCING.md#configuration-comparisons) · [Input provenance](corpus-external/SOURCES.md) · [Reference format](docs/measurements/etalon/SCHEMA.md) · [License scope](NOTICE.md)

## Results on the development registers

The 19 sources come from 16 public files. Each column counts once if any final binding matches an accepted reference property. Table 3 of the paper reports the counts for each configuration. Each result below lists columns (out of 215), roles (62), relations (41) and row schemas (19), in that order.

| Configuration | Initial analysis | Extended comparison |
|---|---:|---:|
| A · Full method | 162, 58, 31, 17 | 156, 56, 30, 15 |
| B · No decoding grammar | 137, 50, 19, 16 | 137, 50, 19, 16 |
| C · Property choice only | 142, 49, 24, 16 | 137, 49, 24, 15 |
| D · No optional refinement | 137, 52, 5, 15 | 134, 52, 5, 14 |
| E · Model-free | 83, 24, 4, 9 | 83, 24, 4, 9 |
| F · Model structure, heuristic binding | 94, 49, 25, 14 | 93, 49, 24, 14 |
| G · Heuristic structure, model binding | — | 104, 30, 8, 9 |

The extended comparison adds G and evaluates all seven configurations on the same references. The full method covered 162 of 215 columns in the initial analysis and 156 in each of four runs with fresh responses. The 18 paired tests compare A with B–G within the extended comparison. [Table 4 inputs](evidence/repeat/statistics.json) group columns by which proposed structures offered an acceptable property.

## Check the reported comparisons without running a model

The statistical recalculation uses the Python standard library. The input records identify columns, roles and relations by source and local ID. They contain no cell samples.

```sh
python3 tools/revision_stats.py --initial evidence/initial/items.json | cmp - evidence/initial/paired.json
python3 tools/revision_stats.py evidence/repeat/items.json | cmp - evidence/repeat/statistics.json
```

Both commands finish silently on agreement. The [worked example](analyses/example/trace.json) follows a binding through validation. The [separate wording check](REPRODUCING.md#worked-example-and-wording-check) for variant C can also be checked offline with `python3 analyses/wording/compare.py` (Supplementary Table S7).

## Install and run

Use Python 3.13 and uv. Building PyICU may require a C++ compiler, ICU headers and pkg-config. The [reproduction notes](REPRODUCING.md) include the macOS setting for the extended comparison.

```sh
uv sync --frozen --python 3.13
. .venv/bin/activate
python -c "import ftmap.build, ftmap.pipeline"
python -m pytest -q
python -m pytest -q -m corpus
umask 077
python tools/run_revision.py --out ../work-example E
```

The last command reads only the 16 corpus files after verifying their hashes. It creates a fresh private workspace, runs the model-free configuration and writes its scores under `../work-example/work-E`. Use a new path for another trial. Live tests require a running local server. Resource benchmarks and live tests are excluded by default.

## Layout

| Path | Contents |
|---|---|
| `src/ftmap/` | Readers, profiles, semantic planning, compilation and execution |
| `src/ftmap/defaults.toml` | Defaults merged with the configuration for each run |
| `src/ftmap/vocab/` | Property catalogue, lexical resources and candidate retrieval |
| `configs/` | Seven configurations, comparison protocol and sensitivity design |
| `docs/measurements/etalon/` | The 19 development references and their schema |
| `corpus-external/` | Public-register inputs and provenance |
| `evidence/` | Original and repeat scores, paired outcomes and exploratory checks |
| `analyses/` | Worked example and post hoc check of the instruction in C |
| `tools/` | Run, export, matching and statistical analysis commands |
| `tests/` | Offline and opt-in checks, including data-boundary and scoring tests |

## Data handling

This checkout includes public register extracts with personal data. Check the [source records](corpus-external/SOURCES.md) and applicable terms before using the inputs. Store runs in a private directory and use only the documented loopback model endpoint. Raw workspaces contain prompts, cells, extracted entities and provenance, even when the report contains only counts. Keep them outside the source tree and out of public archives. Review exported artifacts before sharing. The [MIT license](LICENSE) applies to the authors’ software within the [stated scope](NOTICE.md).
