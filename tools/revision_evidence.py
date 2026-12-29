"""Export value-free, source-aligned evidence and verify the comparison design."""
from __future__ import annotations
import argparse
from collections import Counter
from dataclasses import replace
import json
import os
import re
from statistics import median
from pathlib import Path

import baseline_report as br
import revision_stats as stats
from run_revision import ROOT, GOLD, digest, need, preflight, snapshot, check
from ftmap.config import Config
from ftmap.etalon import load
from ftmap.etalon.score import (_label, _same_property, _bindings_by_column,
                               find_summary, score)
from ftmap.plan.client import stage_of
from ftmap.plan.candidates import assign_property, property_offers
from ftmap.plan.response_schema import valid_pairs, UNMAPPED
from ftmap.profile.columns import ColumnProfile
from ftmap.vocab.catalogue import Catalogue
from ftmap.vocab.shortlist import shortlist
from ftmap.workspace import open_workspace


def documents(cat):
    loaded = [load(str(p),cat) for p in sorted(GOLD.glob("*.etalon.yaml"))]
    docs = {_label(d):d for d in loaded}
    need(len(docs)==len(loaded)==19,"Expected the 19 frozen references")
    return docs


def accepted(col,qname,cat):
    return bool(qname) and any(_same_property(qname,q,cat) for q in (col.answer,*col.accept))


def gold_keys(doc):
    roles = {r.key:False for r in doc.entities if r.producible}
    return dict(columns={c.id:False for c in doc.columns if c.carries_property},
                roles=roles,relations={e.key:False for e in doc.edges
                                      if e.source in roles and e.target in roles})


def project_offers(plan,arm,cat):
    """C offers local property choices. Resolve each with its own participant rule."""
    if arm!="C":
        return br.offered_pairs(plan)
    out = {}
    for r in plan.get("rounds") or []:
        for cid,choices in r["pairs"].items():
            for q in choices:
                assigned=assign_property(q,dict(r["declared"]),cat)
                if assigned:
                    out.setdefault(cid,set()).add(assigned.partition("|")[2])
    return out


def item_record(doc, scored=None, summary=None, plan=None, arm=None, cat=None):
    keys = gold_keys(doc)
    counts = dict(bound=0,among_bound=0,nonproperty=len(doc.columns)-len(keys["columns"]),
                  other_assigned=0,other_wrong=0,matched=0,keys=0,extra_roles=0,
                  extra_relations=0,wrong_endpoints=0,keys_differ=0,keys_empty=0,
                  keys_not_emitted=0,extra_sibling_claims=0)
    result = {**keys,"failed":scored is None,"counts":counts,"schema_ok":False,
              "retrieval":{},"property_decisions":{},"role_verdicts":{},"edge_verdicts":{}}
    if scored is None:
        result["retrieval"]={cid:dict(group="failed",chooser_ok=False) for cid in keys["columns"]}
        return result
    totals=scored.totals()
    need(scored.accounting_valid is True,"Broken ledger")
    result["schema_ok"]=totals["subject_effective"] in ("SUBJECT-AGREE","SUBJECT-ACCEPTABLE")
    e=totals["entities"]
    counts.update(bound=totals["columns"]["bound"],among_bound=totals["columns"]["correct"],
                  other_wrong=totals["no_home"]["stretched"],matched=e["matched"],
                  keys=e["keys_agree"],extra_roles=e["extra"],extra_relations=totals["edges"]["extra"],
                  wrong_endpoints=sum(r.verdict=="EDGE-ENDPOINTS-WRONG" for r in scored.edges),
                  keys_differ=e["keys_differ"],keys_empty=e["keys_empty"],
                  keys_not_emitted=e["keys_none_emitted"],
                  extra_sibling_claims=totals["columns"]["extra_sibling_claims"])
    seen=set()
    for r in scored.entities:
        if r.etalon_key in keys["roles"]:
            need(r.etalon_key not in seen,"Repeated role ID")
            seen.add(r.etalon_key)
            keys["roles"][r.etalon_key]=r.verdict in {"ENTITY-AGREE","ENTITY-GENERALISED"}
            result["role_verdicts"][r.etalon_key]=[r.verdict,r.keys_verdict]
    need(seen==set(keys["roles"]),"Missing role verdict")
    seen=set()
    for r in scored.edges:
        if r.etalon_key in keys["relations"]:
            need(r.etalon_key not in seen,"Repeated relation ID")
            seen.add(r.etalon_key)
            keys["relations"][r.etalon_key]=r.verdict in {"EDGE-AGREE","EDGE-ACCEPTABLE"}
            result["edge_verdicts"][r.etalon_key]=r.verdict
    need(seen==set(keys["relations"]),"Missing edge verdict")
    offers=project_offers(plan,arm,cat)
    reachable=br.reachable(doc,plan,cat)
    initial={}
    for b in plan.get("bindings") or []:
        if b.get("prop") and b["prop"]!=UNMAPPED:
            initial.setdefault(b["column"],set()).add(b["prop"])
    final=_bindings_by_column(summary["structure"])
    rows={r.id:r for r in scored.columns}
    need(len(rows)==len(scored.columns)==len(doc.columns),"Column drift")
    for col in doc.columns:
        row=rows[col.id]
        qnames=[b["prop"] for b in final.get(col.id,()) if b.get("prop")]
        need(all(cat.prop(q) is not None for q in qnames),"Unknown property, cannot export")
        result["property_decisions"][col.id]={"verdict":row.verdict,"properties":qnames}
        if not col.carries_property:
            counts["other_assigned"]+=bool(qnames)
            continue
        correct=bool(row.pipeline and row.verdict in ("AGREE","BOTH-DEFENSIBLE"))
        keys["columns"][col.id]=correct
        offered=any(accepted(col,q,cat) for q in offers.get(col.id,()))
        chosen=any(accepted(col,q,cat) for q in initial.get(col.id,()))
        group="offered" if offered else ("reachable" if reachable[col.id] else "unreachable")
        result["retrieval"][col.id]=dict(group=group,chooser_ok=chosen)
    for layer,num,den in (("columns",counts["among_bound"],totals["columns"]["with_a_property_home"]),
                          ("roles",e["matched"],e["expected"]),
                          ("relations",totals["edges"]["found"],totals["edges"]["expected"])):
        need((sum(keys[layer].values()),len(keys[layer]))==(num,den),layer+" item mismatch")
    return result


def analyze_one(arm,parent,docs,cat):
    out=parent/("work-"+arm)
    status=json.loads((out/"validated.json").read_bytes())
    meta=json.loads((out/"arm.json").read_bytes())
    need(digest(out/"score.json")==status["score_sha256"]
         and digest(out/"prompts.jsonl")==status["cache_sha256"],"Modified result files")
    need(status["arm"]==arm and status["snapshot"]==snapshot()["sha256"],"Input drift")
    cfg=Config.load(str(ROOT/"configs"/(arm+".toml")))
    scores=json.loads((out/"score.json").read_bytes())
    ws=open_workspace(str(out))
    rep=ws.report()
    failed=check(arm,rep,cfg,scores,set(docs))
    need(rep["run_id"]==status["run_id"] and failed==status["failed"],"Wrong run manifest")
    records,inputs={},{}
    for label,doc in docs.items():
        if label in failed:
            records[label]=item_record(doc)
            continue
        summary=find_summary(doc,str(out))
        plan=br._plan_of(ws,summary)
        sc=score(doc,summary,cat)
        need(sc.totals()==scores[label],"Freshly scored result disagrees with score.json")
        records[label]=item_record(doc,sc,summary,plan,arm,cat)
        inputs[label]=(digest(Path(ws.source_dir(summary["safe_id"]))/"profile.json"),
                       br.binding_inputs(plan),br.pairs_by_round(plan))
    # Use a positive allowlist. Never copy paths, prompts, explanations, samples or raw plans.
    metadata = {k:status[k] for k in ("arm","snapshot","run_id","sources_scored","failed",
                                     "declined","seconds","server","generated","hits","score_sha256")}
    metadata.update({k:rep[k] for k in ("started_at","finished_at","model_id","model_revision",
                                        "stages","accounting_valid","incomplete","prompts","columns",
                                        "statements","entities","ftmap_version","followthemoney_version")})
    metadata.update(python=meta["python"],packages=meta["packages"],
                    config_sha256=digest(out/"ftmap.toml"),runner_sha256=meta["runner_sha256"])
    return records,inputs,metadata,scores


def audit_inputs(inputs):
    checks={}
    for a,b in (("A","F"),("A","D"),("A","C"),("E","G")):
        labels=set(inputs[a])&set(inputs[b])
        for label in labels:
            h1,x1,y1=inputs[a][label]
            h2,x2,y2=inputs[b][label]
            need(h1==h2 and x1==x2,f"{a}/{b} profile or structure differs")
            expected={k:property_offers(v) for k,v in y1.items()} if b=="C" else y1
            need(expected==y2,f"{a}/{b} offered options differ")
        checks[a+"-"+b]=dict(verified=len(labels), projected_to_properties=b=="C")
    for label in set(inputs["A"])&set(inputs["B"]):
        need(inputs["A"][label][0]==inputs["B"][label][0],"A/B profile drift")
    checks["A-B"]={"common_profiles":len(set(inputs["A"])&set(inputs["B"]))}
    return checks


def binding_sizes(work, inputs, metadata):
    """Count offered pairs per column occurrence, excluding repair and abstention."""
    sizes = [len(pairs) for _, _, rounds in inputs.values() for pairs in rounds.values()]
    observed = []
    calls = 0
    with (work / "prompts.jsonl").open(encoding="utf-8") as f:
        for line in f:
            user = json.loads(line)["user"]
            if stage_of(user) != "binding":
                continue
            calls += 1
            for line in user.splitlines():
                match = re.match(r"^ *candidates: *(.*)$", line)
                if match:
                    observed.append(sum(bool(x.strip()) for x in match[1].split(";")))
    need(calls == metadata["stages"]["binding"]["generated"], "Binding request count differs")
    need(Counter(sizes) == Counter(observed), "Offered pairs differ between plans and prompts")
    return dict(requests=calls, column_occurrences=len(sizes),
                median=median(sizes) if sizes else None, maximum=max(sizes,default=None),
                above_24=sum(n>24 for n in sizes), histogram=dict(Counter(sizes)),
                plan_and_prompt_distributions_equal=True)


def sensitivity(work,docs,cat,arm="A"):
    cfg=Config.load(str(ROOT/"configs"/(arm+".toml")))
    ws=open_workspace(str(work))
    rows={}
    for label,doc in docs.items():
        summary=find_summary(doc,str(work))
        plan=br._plan_of(ws,summary)
        f=Path(ws.source_dir(summary["safe_id"]))/"profile.json"
        profiles={r["id"]:ColumnProfile(**r) for r in json.loads(f.read_bytes())}
        schemas=sorted({x["schema"] for group in ("entities","edges") for x in plan[group]})
        rows[label]={}
        for size in (12,24,48):
            c=replace(cfg,shortlist_size=size)
            lists={i:shortlist(profiles[i],cat,c,schemas=schemas) for i in plan["shortlists"]}
            offered={}
            for rid,r in enumerate(plan["rounds"]):
                pairs={i:valid_pairs(lists[i],dict(r["declared"]),cat) for i in r["columns"]}
                if size==24:
                    need(lists==plan["shortlists"],"Cannot reproduce reference shortlist")
                    need({i:v for i,v in pairs.items() if v}==r["pairs"],"Cannot reproduce offers")
                for i,vals in pairs.items():
                    offered.setdefault(i,set()).update(p.partition("|")[2] for p in vals)
            rows[label][str(size)]={col.id:any(accepted(col,q,cat) for q in offered.get(col.id,()))
                                    for col in doc.columns if col.carries_property}
    totals={str(k):sum(sum(s[str(k)].values()) for s in rows.values()) for k in (12,24,48)}
    return dict(items=rows,totals=totals)


def write(path,obj):
    with path.open("x",encoding="utf-8") as dst:
        json.dump(obj,dst,sort_keys=True,indent=2,ensure_ascii=False,allow_nan=False)
        dst.write("\n")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("parent",type=Path)
    ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args()
    parent=args.parent.resolve()
    out=args.out.resolve()
    os.chdir(ROOT)
    expected,files=preflight()
    cat=Catalogue.load()
    docs=documents(cat)
    need(set(docs)==expected,"Missing references")
    arms,inputs,meta,scores={},{},{},{}
    for arm in "ABCDEFG":
        arms[arm],inputs[arm],meta[arm],scores[arm]=analyze_one(arm,parent,docs,cat)
    checks=audit_inputs(inputs)
    results=stats.compare(arms)
    size=sensitivity(parent/"work-A",docs,cat)
    observed=results["arms"]["A"]["retrieval"]
    need(size["totals"]["24"]==sum(v for k,v in observed.items() if k.startswith("offered_")),
         "Shortlist analysis disagrees with actual A offers")
    sizes = binding_sizes(parent/"work-A",inputs["A"],meta["A"]) if not meta["A"]["failed"] else None
    out.mkdir(parents=True,exist_ok=False)
    write(out/"items.json",arms)
    write(out/"statistics.json",results)
    write(out/"score.json",scores)
    write(out/"runs.json",meta)
    write(out/"shortlist.json",size)
    write(out/"checks.json",dict(inputs=files,snapshot=snapshot(),paired_inputs=checks,
                                  binding_sizes_A=sizes))
    print("Exported",len(arms),"arms and",len(results["paired"]),"contrasts")


if __name__=="__main__":
    main()
