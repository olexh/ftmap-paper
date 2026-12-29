"""Post hoc C wording check. Run with the packaged revision's environment from its root.
Use python cwording.py PATH_TO_EXPERIMENTS/NEW_WORDING_DIR PATH_TO_EXPERIMENTS/work-A.
The input workspace is used only for the stage cache and checksums. No original file is changed.
"""

import importlib
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()
HERE = Path(__file__).resolve()
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
import run_revision as rev

from ftmap.plan.client import stage_of
from ftmap.plan.prompt import BINDING_SYSTEM


def replace_instruction(prompt):
    first, headers, policy, context, answer = prompt.split("\n\n")
    first = first.replace("property, on one declared entity,", "property")
    policy = (
        'For each column you are given a closed candidate list. Each candidate names a property, for example "Person:name". Choose the property alone. The first compatible declared entity or relationship will receive it. Choose from that list'
        + policy.split("Choose from that list")[1]
    ).replace("wrong pairing", "wrong property")
    context = (
        context.split("Judge the content")[0]
        + "Judge the content, and pick the property that describes the value."
    )
    return "\n\n".join([first, headers, policy, context, answer])


NEW = replace_instruction(BINDING_SYSTEM)


def launch():
    for name in ("propose", "validate"):
        m = importlib.import_module("ftmap.plan." + name)
        rev.need(m.BINDING_SYSTEM == BINDING_SYSTEM, "Different instruction")
        m.BINDING_SYSTEM = NEW
    sys.argv = [sys.argv[0], *sys.argv[2:]]
    runpy.run_module("ftmap.cli", run_name="__main__")


def run(parent, ref):
    rev.need(ROOT.resolve() == rev.ROOT, "Run from repository root")
    rev.need(not parent.is_relative_to(rev.ROOT), "Choose a private directory outside the repository")
    rev.need(not parent.exists(), "Choose an unused directory")
    a = json.loads((ref / "validated.json").read_bytes())
    rev.need(
        a["arm"] == "A"
        and rev.digest(ref / "prompts.jsonl") == a["cache_sha256"]
        and rev.digest(ref / "score.json") == a["score_sha256"]
        and a["snapshot"] == rev.snapshot()["sha256"],
        "Bad workspace",
    )
    parent.mkdir(mode=0o700)
    pre = {
        "check": "post hoc wording sensitivity in C, no change to the primary comparisons",
        "change": "system instruction at binding and repair only, properties instead of pairs, no changes to candidates or assignment",
        "check_script": rev.digest(HERE),
        "before": BINDING_SYSTEM,
        "after": NEW,
        "readout": "correct properties of 215, roles of 62, relations of 41, subjects of 19, disagreements in each direction vs C for columns",
    }
    (parent / "design.json").write_text(json.dumps(pre, ensure_ascii=False, indent=2) + "\n")
    run_cmd = subprocess.run

    def with_instruction(cmd, *a, **kw):
        if cmd[1:4] == ["-m", "ftmap.cli", "run"]:
            cmd = [cmd[0], str(HERE), "--attach-instruction", *cmd[3:]]
        return run_cmd(cmd, *a, **kw)

    (parent / "work-A").symlink_to(ref, target_is_directory=True)
    subprocess.run = with_instruction
    try:
        rev.execute("C", parent)
    finally:
        subprocess.run = run_cmd
        (parent / "work-A").unlink()
    rows = [json.loads(z) for z in (parent / "work-C/prompts.jsonl").read_bytes().splitlines()]
    for row in rows:
        if stage_of(row["user"]) in ("binding", "repair"):
            rev.need(row["system"] == NEW, "Wrong instruction")
            rev.need(
                not any("|" in b.get("binding", "") for b in row["response"].get("bindings", [])),
                "Pair returned",
            )
    print("Property-only system instruction verified.")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["--attach-instruction"]:
        launch()
    elif len(sys.argv) != 3:
        sys.exit(__doc__)
    else:
        run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
