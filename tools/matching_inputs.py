"""Export source names and ontology terms only, never rows or reference labels."""
from __future__ import annotations
import json
from pathlib import Path
import sys

from followthemoney import model
from ftmap.vocab.catalogue import Catalogue
from ftmap.vocab.labels import Labels
from ftmap.workspace import open_workspace


def text(*items):
    return " ".join(dict.fromkeys(" ".join(s.split()) for s in items if s and s.strip()))


def catalogue():
    cat, labels = Catalogue.load(), Labels.load()
    names = {model.schemata[schema].properties[info.name].qname
             for schema in cat.concrete_schemata()
             for info in cat.properties_of(schema).values()
             if cat.bindable(schema, info.qname)}
    targets = {}
    for name in sorted(names):
        info = cat.prop(name)
        targets[name] = {"en": text(name, info.label),
                         "bilingual": text(name, info.label, labels.label_uk(name)),
                         "description": text(info.description)[:130]}
    return targets


def headers(work):
    ws = open_workspace(str(work))
    tables = {}
    for sid in ws.source_ids():
        folder = Path(ws.source_dir(sid))
        summary = json.loads((folder / "summary.json").read_text())
        path = Path(summary["path"])
        relative = Path(*path.parts[path.parts.index("corpus-external"):]).as_posix()
        sheet = summary["source"].get("sheet")
        name = relative + ("#" + sheet if sheet else "")
        profiles = json.loads((folder / "profile.json").read_text())
        if not profiles:
            continue
        if name in tables:
            raise ValueError("Duplicate input table")
        tables[name] = {r["id"]: text(r["header"], r["label"]) for r in profiles}
    if (len(tables), sum(map(len, tables.values()))) != (19, 337):
        raise ValueError("Expected the complete development set")
    return tables


if __name__ == "__main__":
    source, destination = map(Path, sys.argv[1:])
    data = dict(targets=catalogue(), tables=headers(source))
    with destination.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("Targets", len(data["targets"]), "tables", len(data["tables"]),
          "columns", sum(map(len, data["tables"].values())))
