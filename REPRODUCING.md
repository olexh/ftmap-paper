# Reproducing the study

[Check the paper](#configuration-comparisons) · [Run without a model](#environment) · [Run with a model](#local-model) · [Three additional registers](#additional-public-registers) · [Column matchers](#published-column-matchers)

## Configuration comparisons

Use Python 3.13 at the repository root. A ZIP download is enough for these
checks. No extra packages are needed. The second command is silent on a match.

```sh
python3 tools/paper_results.py
python3 tools/revision_stats.py evidence/repeat/items.json | cmp - evidence/repeat/statistics.json
python3 analyses/wording/compare.py
```

Expect **156 of 215 columns for A** and **83 for E**. Add `--json` to the
first command for details. The last command checks Table S7.

| What to check | Evidence |
|---|---|
| Source and item decisions | [Items](evidence/repeat/items.json) · [Scores](evidence/repeat/score.json) · [Reference format](docs/measurements/etalon/SCHEMA.md) |
| Tables 1, 3, 4, S2a, S2c and S3 | [Statistics](evidence/repeat/statistics.json) · [Comparison protocol](configs/PROTOCOL.md) |
| Table 5 and Table S5 | [First property per column](evidence/repeat/matching.json) |
| Execution totals and candidate counts | [Execution](evidence/repeat/execution.json) · [Checksums and histogram](evidence/repeat/checks.json) · [Shortlists](evidence/repeat/shortlist.json) |

The [original run of A](evidence/initial/items.json) matched 162 columns, 58 roles,
31 relations and 17 row schemas. [Three fresh runs](evidence/initial/ablations.json)
each yielded 156, 56, 30 and 15. The [A–G comparison](evidence/repeat) uses a
single series in which A gave the latter counts. Fresh responses can vary.
We keep raw prompts and responses private because they can contain personal data.

The [distribution manifest](evidence/distribution.json) records the changes to documentation,
vocabulary metadata, a reference explanation and its checksum. The original file
hashes remain in [the study manifest](evidence/repeat/checks.json).

## Environment

Use a **Git clone** for the test suite. One test checks Git’s ignore rules.
Run the commands below in a POSIX shell with Python 3.13 and `uv`. See the
[run records](evidence/repeat/runs.json) for package versions. The study used
Python 3.13.2 on an Apple M3 Max with 48 GB of memory.

If PyICU needs compiling, install ICU headers, `pkg-config` and a C++ compiler.
For Homebrew ICU 78, run this first.

```sh
export PKG_CONFIG_PATH="$(brew --prefix icu4c@78)/lib/pkgconfig:$PKG_CONFIG_PATH"
```

Install the [locked dependencies](uv.lock) with the default development group,
which includes `jsonschema`. Run the tests and create a private directory beside
the repository. Keep this terminal open.

```sh
umask 077
uv sync --frozen --python 3.13
. .venv/bin/activate
python -m pytest -q
python tools/prepare_debtors.py --download
python -m pytest -q -m corpus
root="$PWD"
work=$(mktemp -d "$(dirname "$root")/work-ftmap.XXXXXXXX")
echo "$work"
```

The [sampling script](tools/prepare_debtors.py) downloads a 738 MB archive
from the publisher and checks both the ZIP and the resulting 52,737 rows.
If you already have [version 1016](corpus-external/SOURCES.md#slice-rules),
use `--archive /path/to/29-ex_csv_erb.zip` instead of `--download`. The
sample stays local. The offline checks above need no register files.

Allow at least 10 GB of free space before each configuration. Use a new
directory for each series. It may contain personal data.

### Run E without a model

The runner verifies the [16 files](corpus-external/SOURCES.md)
and scores 19 sources. Two empty worksheets are excluded.

```sh
python tools/run_revision.py --out "$work" E
```

Expect 83 columns, 24 roles, 4 relations and 9 row schemas in
`$work/work-E/validated.json`. See `score.json` alongside it for each source.

## Local model

Download the [Gemma 4 26B-A4B GGUF](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/blob/c099eb48e663fd284577b04978a94ffccb261841/gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf)
(17 GB). Keep the filename and put [llama-server b10360](https://github.com/ggml-org/llama.cpp/tree/48d22e295)
on your `PATH`. In a **second terminal** at the repository root, substitute
the local model path.

```sh
. .venv/bin/activate
bash tools/serve_revision.sh /path/to/gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf
```

The [launcher](tools/serve_revision.sh) checks the model checksum and server
version. Leave it running on `127.0.0.1:8080` with one slot and a 32,768-token
context. Keep this endpoint private.

## Main series and scoring

Return to the **first terminal** after running E. Start with A because C, D
and F reuse its responses. Keep failed trials in the results. A failed
source scores zero on its eligible items.

```sh
export NO_PROXY=127.0.0.1,localhost
export no_proxy="$NO_PROXY"
python tools/run_revision.py --out "$work" A B F G C D
python tools/revision_evidence.py "$work" --out "$work/repeat"
python tools/audit_lexicon.py "$work/work-E" "$work/repeat/lexical-overlap.json"
python tools/revision_stats.py "$work/repeat/items.json" | cmp - "$work/repeat/statistics.json"
```

To compare your decisions and counts with the paper, run
`python tools/paper_results.py --work "$work"`. It exits with an error on a
difference. Inspect `$work/repeat/items.json` and the individual
`validated.json` files. To export only A’s execution counts, run
`python tools/paper_results.py --export-execution "$work"`.

## Additional public registers

For these [three registers](evidence/pilot/sources.json), we fixed the
[original labels](evidence/pilot/reference) [before prediction](evidence/pilot/freeze.json).
The first author then reviewed all 35 columns and approved two
[corrections](evidence/pilot/reviewed/review.json). Rescoring the saved plans
left both totals unchanged at 15/24 for A and 4/24 for E.
There was no independent second annotation.

```sh
python tools/prepare_pilot.py "$work/pilot" --fetch
```

Use an unmodified checkout. The helper verifies the [code, inputs and
references](evidence/pilot/freeze.json) by checksum. If a publisher updates a file, replace `--fetch` with
`--local /path/to/inputs` and supply the exact [study copies](evidence/pilot/sources.json).

The loop runs E and A with the [local server](#local-model) available. To run
only E without a server, replace `for variant in E A` with `for variant in E`.

```sh
(
    set -e
    cd "$work/pilot"
    for variant in E A
    do
        python -m ftmap.cli run inputs --config "$root/configs/$variant.toml" --out "work-$variant"
        python "$root/tools/score_pilot.py" "$work/pilot" "$variant" > "pilot-$variant.json"
    done
)
```

Compare `tables` with [E](evidence/pilot/reviewed/pilot-E.json) and
[A](evidence/pilot/reviewed/pilot-A.json). Add `--original` to the scoring
command to use the initial references. Run IDs and timestamps will differ.

## Published column matchers

Both [matchers](configs/MATCHING.md) use the headers from E. Run COMA in a
separate environment.

```sh
mkdir -m 700 "$work/matching"
python tools/matching_inputs.py "$work/work-E" "$work/matching/inputs.json"
uv venv --python 3.13 "$work/valenv"
uv pip install --python "$work/valenv/bin/python" -r tools/requirements-coma.txt
"$work/valenv/bin/python" -B tools/match_coma.py "$work/matching"
```

After exporting the main series, use A’s server for the prompt comparison
and score both matchers.

```sh
python tools/match_prompt.py "$work/matching"
python tools/score_matching.py "$work/matching" "$work/repeat/items.json" "$work/repeat/matching.json"
```

## Worked example and wording check

The [worked example](analyses/example/trace.json) shows how A assigned
`Person:name` to column `c6`. A later rule checked the key. Inspect your
own A and D runs with `python analyses/example/trace.py "$work"`.

The [alternative wording](analyses/wording/comparison.json) for C matched 143
columns. The main analysis uses the original 137. To repeat this exploratory
check with the local server, run the following after A and C.

```sh
python analyses/wording/cwording.py "$work/check-C" "$work/work-A" &&
    python analyses/wording/compare.py "$work" "$work/check-C" > "$work/check-C/paired.json"
```

## Optional deployment and memory checks

To test the running server without changing the project defaults, use a
separate directory.

```sh
mkdir -m 700 "$work/live-test"
cp configs/A.toml "$work/live-test/ftmap.toml"
(
    cd "$work/live-test" || exit 1
    python -m pytest -q -m live "$root/tests/test_client_live.py"
)
```

Run memory benchmarks separately with `python -m pytest -q -m slow -rxXs`.
The million-row test exceeds the 600 MB memory limit. This is an expected failure.

## Header matches

For each input file, the script withholds property spellings matching a
normalised header on any sheet of that file. It leaves the ontology labels,
other spellings and role rules available. E needs no model. A reuses its
saved structure and relation responses, then runs binding and repair with
the local server. Run each command once per workspace.

```sh
python tools/withhold_headers.py E --work "$work"
python tools/withhold_headers.py A --work "$work"
```

Compare `$work/masked-E/results.json` and `$work/masked-A/results.json`
with the [E](evidence/sensitivity/withhold-E.json) and
[A](evidence/sensitivity/withhold-A.json) records. This measures the
contribution of exact matches on the original files. It does not remove
all knowledge of the sources.

## Sensitivity and strict replay

For the [shortlist comparison](configs/SENSITIVITY.md), keep the server
running. Only binding and repair generate new responses.

```sh
python tools/replay_variants.py "$work" --out "$work/sensitivity" 12 48
```

**Stop the server** before replaying your own run of A. This requires its
saved responses. The check compares plans, final structures and scores at
the original limit of 24 candidates.

```sh
python tools/replay_variants.py "$work" --out "$work/sensitivity" 24
```

## Distribution boundary

Keep prompts, raw responses, cell samples, normalized tables and graphs in
the private workspace. Review exports and [reuse terms](NOTICE.md) before sharing.
