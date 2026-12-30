# Reproducing the study

## Configuration comparisons

The main comparison in the revised paper uses [evidence/repeat](evidence/repeat) throughout. Each success contributes once to a count. Start with the following checks at the repository root. They need only the Python standard library. The second command is silent when the recalculated file agrees byte for byte.

```sh
python3 tools/paper_results.py
python3 tools/revision_stats.py evidence/repeat/items.json | cmp - evidence/repeat/statistics.json
python3 analyses/wording/compare.py
```

Use `python3 tools/paper_results.py --json` for details. The [item records](evidence/repeat/items.json) identify each decision by source and local ID. The [statistics](evidence/repeat/statistics.json) include Tables 1, 3 and 4, the paired outcomes for A and E in Table S2a, the common sources in Table S2c and all 18 comparisons in Table S3. The [execution counts](evidence/repeat/execution.json) give the numbers of records, cells, values, instances and statements by source in A. The [histogram](evidence/repeat/checks.json) counts admissible pairs before repair. The [one-choice comparison](evidence/repeat/matching.json) supplies Table 5. See the [protocol](configs/PROTOCOL.md) for the planned comparisons.

The [earlier A–F analysis](evidence/initial) is retained for provenance. Its 162 matches in A came from a different set of generated responses. The seven-configuration study uses the run with 156 matches and complete item records for A–G. In that study C, D and F reuse specified responses from A. Generating responses afresh can change the results even with the same settings. Strict replay checks whether the same saved responses give the same plans and scores. The repository omits raw responses because they may contain personal data.

## Environment

The comparison used Python 3.13.2 on Apple M3 Max hardware with 48 GB of unified memory. Use the supplied `uv.lock` with the default dependency groups. A standalone pip installation of this revision also needs `jsonschema>=4`, which is in the development group. The main environment used FollowTheMoney 4.10.2, rigour 2.3.1, RapidFuzz 3.14.5, PyICU 2.16.2, openpyxl 3.1.5, xlrd 2.0.2 and httpx 0.28.1. The isolated Valentine environment for COMA installed RapidFuzz 3.14.7. Its full set of package versions is listed in tools/requirements-coma.txt.

Run commands from the repository root in a POSIX shell. If PyICU needs a local build, install the platform ICU development headers, pkg-config and a C++ compiler. For the keg-only Homebrew ICU used in the repeat, run this first.

```sh
export PKG_CONFIG_PATH="$(brew --prefix icu4c@78)/lib/pkgconfig:$PKG_CONFIG_PATH"
```

```sh
umask 077
uv sync --frozen --python 3.13
. .venv/bin/activate
python -c "import ftmap.pipeline, ftmap.build.execute, ftmap.build.emit"
python -m pytest -q
python -m pytest -q -m corpus
export NO_PROXY=127.0.0.1,localhost
export no_proxy="$NO_PROXY"
root="$(pwd)"
work="$(dirname "$root")/work-reproduction"
mkdir -m 700 "$work"
```

Choose a fresh, private work directory outside the repository. Budget space for several copies of normalized data, statements and logs, plus the approximately 17 GB model. The runner checks every file against the SHA-256 digest in the reference, refuses unexpected inputs or an existing run directory and requires free space. For a quick end-to-end check run E first. It makes no generation requests.

```sh
python tools/run_revision.py --out "$work" E
```

The verification expects 19 scored sources from 16 files plus two empty worksheets. Verify the actual inputs against `evidence/repeat/checks.json`. The implementation fingerprint covers source files, lexical resources, configurations A–G, the primary protocol, lock, project file, baseline fixture and all 19 scored references. It is a content digest, separate from a Git commit or a release DOI.

## Local model

Obtain [the pinned Unsloth GGUF](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/blob/c099eb48e663fd284577b04978a94ffccb261841/gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf) under its applicable terms. Retain the original name `gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf`. The file has 17,010,980,576 bytes and SHA-256 `ef728c8e0c337fd1067b947af006e38a9ef2419e56feced4fd29b4bf0636e30c`. We verified the weights against this digest.

In a second terminal at the repository root, activate the environment and use [llama.cpp build b10360](https://github.com/ggml-org/llama.cpp/tree/48d22e295). Pass the path to the GGUF as the sole argument. The script checks the digest and server build, then binds one slot to 127.0.0.1 on port 8080 with 32,768 tokens. Keep the terminal open. Use the same deployment for all live variants. Do not expose it to a network.

```sh
. .venv/bin/activate
bash tools/serve_revision.sh /path/to/gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf
```

## Main series and scoring

Use the first terminal after the local server is ready. The order below matches the repeat. The [protocol](configs/PROTOCOL.md) defines each arm, comparison and failure policy. A and B start empty. C and F take only the structure, split and edge entries from A. D also takes A’s initial binding responses. G uses the heuristic upstream policy with a fresh model binder. A trial with a genuinely failed source is a result. Keep its failure record. An interruption or invalid ledger requires investigation before resuming with remaining configurations.

```sh
python tools/run_revision.py --out "$work" A B F G C D
python tools/revision_evidence.py "$work" --out "$work/repeat"
python tools/audit_lexicon.py "$work/work-E" "$work/repeat/lexical-overlap.json"
python tools/revision_stats.py "$work/repeat/items.json" | cmp - "$work/repeat/statistics.json"
```

After exporting the seven configurations, compare your decisions and execution counts with the paper. This command reads your completed workspace without contacting the model. It exits with an error if the fresh run differs in any decision or execution count. A difference needs inspection and does not by itself indicate an installation failure.

```sh
python tools/paper_results.py --work "$work"
```

To inspect only the aggregate counts of a new run of A, use `python tools/paper_results.py --export-execution "$work"`. The export reads numeric counters from the profiles and summaries and uses the published source labels. It omits cell samples, generated text and private paths.

See `work-X/validated.json` for run identity, failures, counts, cache hits, model generation and checksums. `score.json` contains per-source evaluator totals. `items.json` preserves outcomes by source and item. A failed source receives no successful items. `statistics.json` shows raw and Holm-adjusted p-values from exact conditional McNemar tests and sign flips within sources and files. The three families of 18 tests are adjusted separately. The common A–B subset is descriptive. For A, F, G and E, `conditional_coverage` partitions the 215 columns by whether the model and heuristic structures offered an acceptable property. It reports final coverage for each policy within those same sets. The partition is omitted if any of these four trials failed on a source. `shortlist.json` recalculates candidate availability using A’s structure, with an exact check at 24. `runs.json` and `checks.json` report the environment and the input checks.

## Additional public registers

The [selection rule](evidence/pilot/selection.json), screening, [source record](evidence/pilot/sources.json), input hashes and provisional reference files were fixed before any pilot predictions. The [freeze record](evidence/pilot/freeze.json) preserves the hashes of the inputs, the provisional annotations and the original preparation script. The reference files are the scoring inputs. The pilot has no independent human validation and uses separate denominators. Section 3.5 describes how the labels were prepared. No pilot rows are distributed here.

```sh
python tools/prepare_pilot.py "$work/pilot" --fetch
(
    set -e
    cd "$work/pilot" || exit 1
    for variant in E A
    do
        python -m ftmap.cli run inputs --config "$root/configs/$variant.toml" --out "work-$variant"
        python -m ftmap.cli etalon reference --out "work-$variant" --json > "score-$variant.json"
    done
)
python tools/score_pilot.py "$work/pilot" E > "$work/pilot/pilot-E.json"
python tools/score_pilot.py "$work/pilot" A > "$work/pilot/pilot-A.json"
```

Compare the `tables` field with [pilot E](evidence/pilot/pilot-E.json) and [pilot A](evidence/pilot/pilot-A.json). Each run has its own identifier and start time. The exporter reads the recorded start of the run. The original pilot recorded the time the launcher started. Fresh model responses can change the scores for A.

The portal can replace or withdraw resources. With locally retained exact files substitute `--local /path/to/inputs` for `--fetch`. Never substitute a newer resource while retaining the same reference or run label. The helper verifies the sizes, hashes, three input paths and annotations before staging.

## Published column matchers

The [matching protocol](configs/MATCHING.md) records the target space, ordering, ties, abstentions, thresholds and adaptation of the one-to-many prompt. The matching input generator reads the same header positions as E. No gold role, gold shortlist or cell sample is supplied to these matchers. COMA uses an isolated environment to avoid changing the pipeline dependencies. The prompt baseline uses the main environment and local server.

```sh
mkdir -m 700 "$work/matching"
python tools/matching_inputs.py "$work/work-E" "$work/matching/inputs.json"
uv venv --python 3.13 "$work/valenv"
uv pip install --python "$work/valenv/bin/python" -r tools/requirements-coma.txt
"$work/valenv/bin/python" -B tools/match_coma.py "$work/matching"
python tools/match_prompt.py "$work/matching"
python tools/score_matching.py "$work/matching" "$work/repeat/items.json" "$work/repeat/matching.json"
```

COMA uses Valentine’s Python implementation of COMA 3.0. The second comparator is an adaptation of the published prompt design. A single positive decision is evaluated per input position. Outputs for integrated policies are also evaluated after projection to the schema defining the property. The standard integrated score separately allows any acceptable binding per column. Avoid comparing these task-specific counts to F1 on unrelated benchmarks.

## Worked example and wording check

The [example](analyses/example/trace.json) traces the name of the enforcement officer in Sections 3.2–3.5. In A the model chose `Person:name` for column `c6`. A later rule checked the key, so the last decision is recorded as `rule`. The trace also records six rejected links and the two final links. To inspect your own runs of A and D, use `python analyses/example/trace.py "$work"`.

Configuration C covered 137 columns. A post hoc check used the same inputs and asked for a property alone during binding and repair. It covered 143 columns, gaining nine and losing three. The number of recovered relations fell from 24 to 23. The paired tests use the 137-column result. Run `python3 analyses/wording/compare.py` to recalculate Table S7 from the [paired outcomes](analyses/wording/comparison.json), with no model or source files.

For a fresh wording check, keep the local server running after the main series. Run these commands in the first terminal. They reuse the upstream responses from A and compare the two runs of C. Choose a new output directory each time.

```sh
python analyses/wording/cwording.py "$work/check-C" "$work/work-A" &&
    python analyses/wording/compare.py "$work" "$work/check-C" > "$work/check-C/paired.json"
```

## Sensitivity and strict replay

The [additional protocol](configs/SENSITIVITY.md) fixes the comparison at 12 and 48 candidates against the 24-candidate A. Keep the model running for the first command. It regenerates only model binding and repair. Stop the server before the second command for a strict replay with generation disabled. Run the commands in the first terminal.

```sh
python tools/replay_variants.py "$work" --out "$work/sensitivity" 12 48
python tools/replay_variants.py "$work" --out "$work/sensitivity" 24
```

For a strict replay, keep the responses from the corresponding run of A. The check requires identical source scores, intermediate plans and final structures.

## Optional deployment and memory checks

The three live client tests need the same local server. Run them after the experiments that generate new responses and before stopping the server for strict replay. An isolated working directory supplies the model identity without changing the packaged defaults.

```sh
mkdir -m 700 "$work/live-test"
cp configs/A.toml "$work/live-test/ftmap.toml"
(
    cd "$work/live-test" || exit 1
    python -m pytest -q -m live "$root/tests/test_client_live.py"
)
```

The upstream synthetic test for a birth date asked the model to select a participant–property pair but accepted only a bare property or abstention in its JSON schema. The model abstained. We kept the same synthetic prompt and the same required property, supplied the production binding schema and checked both the column and the selected pair. All three live tests then passed. This correction is confined to the test. It did not change the pipeline or any experimental result.

The resource checks are separate from the scoring experiment. Run `python -m pytest -q -m slow -rxXs` from the project root on a machine with adequate free memory and temporary space. These checks generate large synthetic files and load two public workbooks. The upstream suite marks the 600 MB total-memory ceiling on the million-row test as an expected failure. This limit applies to the entire process, including the input table.

## Reading the original source comments

The source snapshot retains historical references to development notes and local run labels. The files needed for this study are listed in [the input checks](evidence/repeat/checks.json). Use the commands above for the current test suite and resource checks. The same team evaluated both sets of configurations on the development sources.

## Distribution boundary

Never archive a complete workspace, `prompts.jsonl`, profile, normalized file, statement log, derived graph or full model response. The evidence exports are limited to input identifiers, checksums, configuration, counts, ontology choices and scoring decisions. Public input files may include personal data. Reuse rights for inputs, reference data and vocabularies require separate consideration from the [software license](NOTICE.md).
