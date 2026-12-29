# ftmap

ftmap compiles tables into [FollowTheMoney](https://followthemoney.tech/) mappings. For example, a debtor and an enforcement officer can both have a name. The mapping must say which person each column describes. A local model proposes roles and properties, and deterministic code validates and executes the plan. A model-free configuration uses heuristics throughout.

This repository accompanies *Grammar-constrained planning with a local language model for ontology-based integration of heterogeneous tabular data*.

[Reproduce the experiments](REPRODUCING.md) · [Configurations](configs/PROTOCOL.md) · [Input provenance](corpus-external/SOURCES.md) · [Reference format](docs/measurements/etalon/SCHEMA.md) · [License scope](NOTICE.md)

## Results on the development registers

The 19 sources come from 16 public files. Each column counts once if any final binding matches an accepted reference property. The full method is A and the model-free configuration is E.

| Run | Columns | Roles | Relations | Row schemas |
|---|---:|---:|---:|---:|
| A, original September run | 162/215 | 58/62 | 31/41 | 17/19 |
| A, December repeat with fresh responses | 156/215 | 56/62 | 30/41 | 15/19 |
| E, both series | 83/215 | 24/62 | 4/41 | 9/19 |

The September item records come from replaying the original responses. The full cache no longer survives. Three later September runs and the December repeat each covered 156 columns. A new generation can produce different results. The commands below verify the recorded comparisons without regenerating responses.

## Check the reported comparisons without running a model

The statistical recalculation uses the Python standard library. The input records identify columns, roles and relations by source and local ID. They contain no cell samples.

```sh
python3 tools/revision_stats.py --september evidence/september/items.json | cmp - evidence/september/paired.json
python3 tools/revision_stats.py evidence/repeat/items.json | cmp - evidence/repeat/statistics.json
```

Both commands finish silently on agreement. The [worked example](analyses/example/trace.json) follows a binding through validation. The [separate wording check](REPRODUCING.md#worked-example-and-wording-check) for variant C can also be checked offline with `python3 analyses/wording/compare.py` (Supplementary Table S7).

## Install and run

Use Python 3.13 and uv. Building PyICU may require a C++ compiler, ICU headers and pkg-config. The [reproduction notes](REPRODUCING.md) include the macOS setting used for the repeat.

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
