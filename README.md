# ftmap

ftmap compiles tables into [FollowTheMoney](https://followthemoney.tech/) mappings. For example, a debtor and an enforcement officer can both have a name. The mapping must say which person each column describes. A local model proposes roles and properties, and deterministic code validates and executes the plan. A model-free configuration uses heuristics throughout.

This repository accompanies *Grammar-constrained planning with a local language model for ontology-based integration of heterogeneous tabular data*.

[Reproduce the experiments](REPRODUCING.md) · [Configurations](REPRODUCING.md#configuration-comparisons) · [Input provenance](corpus-external/SOURCES.md) · [Reference format](docs/measurements/etalon/SCHEMA.md) · [License scope](NOTICE.md)

## Results on the development registers

The revised paper reports all seven configurations on the same 19 sources from 16 public files. The results come from [evidence/repeat](evidence/repeat). In Table 3 each column counts once if any final binding matches an accepted reference property.

| Configuration | Columns / 215 | Roles / 62 | Relations / 41 | Row schemas / 19 |
|---|---:|---:|---:|---:|
| A · Full method | 156 | 56 | 30 | 15 |
| B · No decoding grammar | 137 | 50 | 19 | 16 |
| C · Property choice only | 137 | 49 | 24 | 15 |
| D · No optional refinement | 134 | 52 | 5 | 14 |
| E · Model-free | 83 | 24 | 4 | 9 |
| F · Model structure, heuristic binding | 93 | 49 | 24 | 14 |
| G · Heuristic structure, model binding | 104 | 30 | 8 | 9 |

The full method matched 156 of 215 eligible columns (72.6%). The model-free method matched 83 (38.6%). For the comparison with published matchers, Table 5 counts only the first assigned property, giving 156 and 82 matches respectively. The [earlier study records](evidence/initial) remain available separately.

## Check the results without running a model

Run this command at the repository root with Python 3.13. It uses only the standard library and the public evidence files. It reads no register rows and makes no network requests.

```sh
python3 tools/paper_results.py
```

The report prints Table 3 and the one-choice comparison. It recalculates all 18 paired tests and checks the execution totals. Use `python3 tools/paper_results.py --json` for the underlying counts, intervals and histogram. See [reproduction instructions](REPRODUCING.md#configuration-comparisons) for independent checks, a fresh run and replay.

## Install and run

Use Python 3.13 and uv. Building PyICU may require a C++ compiler, ICU headers and pkg-config. The [reproduction notes](REPRODUCING.md) include the macOS setting used in the paper.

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
