"""Evaluate all matching policies on exactly the same public input positions."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from followthemoney import model
from ftmap.etalon.score import _column_row
from revision_evidence import documents, accepted, Catalogue, need, write


def canonical(name):
    if not name:
        return None
    schema, prop = name.split(":",1)
    return model.schemata[schema].properties[prop].qname


def compare(data, docs, methods, cat):
    need(set(data["tables"])==set(docs), "Unexpected input tables")
    target = set(data["targets"])
    need(len(target)==426 and all(canonical(q)==q for q in target),"Catalogue drift")
    out={}
    feasible = 0
    for label,doc in docs.items():
        ids={c.id for c in doc.columns}
        need(ids==data["tables"][label].keys(),"Missing column IDs")
        feasible+=sum(any(accepted(c,q,cat) for q in target)
                      for c in doc.columns if c.carries_property)
    for method, pred in methods.items():
        need(set(pred)==set(docs), "Prediction source mismatch")
        tables={}
        n=Counter()
        for label,doc in docs.items():
            rows=pred[label]
            need(set(rows)==set(data["tables"][label]),"Incomplete prediction")
            tables[label]={}
            for col in doc.columns:
                row=rows[col.id]
                choice=row["prediction"]
                if choice is not None:
                    need(cat.prop(choice) is not None,"Unknown property")
                    if not method.startswith("ftmap"):
                        need(choice in target, "Out of catalogue")
                bound=bool(choice)
                good=bool(col.carries_property and accepted(col,choice,cat))
                bindings={col.id:[{"prop":choice}]} if bound else {}
                verdict=_column_row(col,bindings,{},set(),cat).verdict
                if col.carries_property:
                    n["eligible"]+=1
                    n["bound"]+=bound
                    n["accepted"]+=good
                    n["wrong"]+=bound and not good
                    n["abstain"]+=not bound
                    need(good==(bound and verdict in ("AGREE","BOTH-DEFENSIBLE")),"Scorer mismatch")
                else:
                    n["other"]+=1
                    n["other_assigned"]+=bound
                    n["other_error"]+=verdict=="STRETCHED"
                n["ties"]+=row.get("ties",0)>1
                n["multiple"]+=row.get("positives",0)>1
                n["unparseable"]+=row.get("status") in ("invalid","malformed")
                n["all"]+=1
                tables[label][col.id]=dict(prediction=choice,correct=good,
                    status=row.get("status","match" if bound else "abstain"),verdict=verdict)
        need((n["eligible"],n["other"],n["all"])==(215,122,337),"Unexpected denominators")
        need(n["accepted"]+n["wrong"]==n["bound"] and n["bound"]+n["abstain"]==215,"Tally")
        out[method]={"counts":dict(n),"predictions":tables}
    return {"feasible":feasible,"candidates":len(target),"methods":out}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder",type=Path)
    ap.add_argument("items",type=Path)
    ap.add_argument("output",type=Path)
    args=ap.parse_args()
    raw=(args.folder/"inputs.json").read_bytes()
    inputs=json.loads(raw)
    methods={}
    provenance={}
    for name in ("coma-bilingual","coma-en","prompt"):
        meta=json.loads((args.folder/(name+".json")).read_bytes())
        need(meta["inputs_sha256"]==hashlib.sha256(raw).hexdigest(),"Matching inputs changed")
        metadata=("method","script_sha256","server","targets") if name=="prompt" else ("method","version","labels")
        provenance[name]={key:meta[key] for key in metadata}
        if name=="prompt":
            digest=hashlib.sha256(Path(__file__).with_name("match_prompt.py").read_bytes()).hexdigest()
            need(meta["script_sha256"]==digest and meta["targets"]==len(inputs["targets"]),
                 "Prompt implementation or catalogue changed")
        else:
            need(meta["version"]=="1.1.1" and meta["labels"]==name.removeprefix("coma-"),
                 "Wrong matching implementation or target language")
        methods[name]=meta["predictions"]
    arms=json.loads(args.items.read_bytes())
    for arm in "AE":
        for mode in ("first","canonical"):
            result={}
            for label,src in arms[arm].items():
                need(not src["failed"],"Define failure policy for this input")
                result[label]={}
                for cid,p in src["property_decisions"].items():
                    qnames=p["properties"]
                    first=qnames[0] if qnames else None
                    result[label][cid]={"prediction":canonical(first) if mode=="canonical" else first,
                                        "positives":len(qnames)}
            methods[f"ftmap-{arm}-{mode}"]=result
    cat=Catalogue.load()
    output=compare(inputs,documents(cat),methods,cat)
    output["implementations"]=provenance
    p=methods["prompt"]
    output["generation"]={k:sum(r[k] for s in p.values() for r in s.values())
                          for k in ("prompt_tokens","completion_tokens")}
    output["generation"]["calls"]=sum(r["status"]!="blank" for s in p.values() for r in s.values())
    output["generation"]["input_sha256"]=hashlib.sha256(raw).hexdigest()
    write(args.output,output)
    print("Available gold answers",output["feasible"])
    for name,r in output["methods"].items():print(name,r["counts"])


if __name__=="__main__":
    main()
