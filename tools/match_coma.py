"""Schema-only COMA. Run in a separate environment with requirements-coma.txt."""
from collections import defaultdict
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import sys

import pandas as pd
from valentine import valentine_match
from valentine.algorithms import Coma


def match(data, labels):
    target = {row[labels]: key for key, row in data["targets"].items()}
    if len(target) != len(data["targets"]):
        raise ValueError("Non-unique target")
    result = {}
    for table, columns in data["tables"].items():
        source = list(dict.fromkeys(v for v in columns.values() if v))
        options = defaultdict(list)
        if source:
            pairs = valentine_match([pd.DataFrame(columns=source), pd.DataFrame(columns=list(target))],
                                    Coma(use_schema=True, use_instances=False,
                                         max_n=0, threshold=0.0, delta=0.15),
                                    df_names=[table.split("/")[-1], "FollowTheMoney"])
            for pair, sim in pairs.items():
                if math.isfinite(sim) and sim > 0:
                    options[pair.source_column].append((-sim, target[pair.target_column]))
        result[table] = {}
        for cid, header in columns.items():
            ranked = sorted(options.get(header, []))
            neg, qname = ranked[0] if ranked else (None, None)
            result[table][cid] = {"prediction": qname, "similarity": -neg if ranked else None,
                                  "ties": sum(v == neg for v, _ in ranked),
                                  "candidates": len(ranked)}
    return result


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    raw = (folder / "inputs.json").read_bytes()
    data = json.loads(raw)
    for labels in ("bilingual", "en"):
        result = match(data, labels)
        count = sum(bool(r["prediction"]) for t in result.values() for r in t.values())
        print(labels, "tables", len(result), "top-1 predictions", count, flush=True)
        with (folder / f"coma-{labels}.json").open("x") as f:
            json.dump(dict(method="COMA", version=importlib.metadata.version("valentine"),
                           labels=labels, inputs_sha256=hashlib.sha256(raw).hexdigest(),
                           predictions=result), f, indent=2, ensure_ascii=False)
            f.write("\n")
