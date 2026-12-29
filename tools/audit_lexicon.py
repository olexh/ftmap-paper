"""Exact normalized lexical overlap, separately for references and observed fields."""
from collections import Counter
from pathlib import Path
import json
import sys

from ftmap.etalon.score import find_summary
from ftmap.vocab.catalogue import Catalogue
from ftmap.vocab.shortlist import fold, fold_header, load_lexicon, resolved_spellings
from ftmap.workspace import open_workspace
from revision_evidence import documents, need, write


def audit(work):
    cat, lex = Catalogue.load(),load_lexicon()
    ws = open_workspace(str(work))
    modes = ("reference_header","observed_header","observed_header_or_label")
    totals, items = {m:Counter() for m in modes}, {}
    for label, doc in documents(cat).items():
        summary = find_summary(doc,str(work))
        path = Path(ws.source_dir(summary["safe_id"])) / "profile.json"
        fields = {row["id"]:row for row in json.loads(path.read_bytes())}
        items[label]={}
        for col in doc.columns:
            if not col.carries_property:
                continue
            names = [col.answer,*col.accept]
            aliases = {fold(t) for q in names for t in resolved_spellings(lex,cat,q)}
            ontology = {fold(t) for q in names for t in (cat.prop(q).name,cat.prop(q).label)}
            observed = fields[col.id]["header"]
            secondary = fields[col.id]["label"]
            items[label][col.id]={}
            for mode,values in zip(modes,([col.header],[observed],[observed,secondary]),strict=True):
                ts = {fold_header(x) for x in values if x} - {""}
                hit_lex,hit_ont = bool(ts & aliases),bool(ts & ontology)
                totals[mode]["n"]+=1
                totals[mode]["resolved_spellings"]+=hit_lex
                totals[mode]["ontology_name_or_label"]+=hit_ont
                totals[mode]["union"]+=hit_lex or hit_ont
                totals[mode]["both"]+=hit_lex and hit_ont
                items[label][col.id][mode]=[hit_lex,hit_ont]
    need(all(t["n"]==215 for t in totals.values()),"Lexical audit denominator")
    return {"totals":totals,"items":items,"item_order":["resolved_spellings","ontology_name_or_label"]}


if __name__=="__main__":
    result=audit(Path(sys.argv[1]).resolve())
    write(Path(sys.argv[2]),result)
    print(result["totals"])
