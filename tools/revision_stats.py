"""Recompute the paired contrasts using only public, value-free item records."""
from __future__ import annotations

import argparse
from collections import Counter
from math import comb, sqrt
import json
from pathlib import Path

LAYERS = {"columns":215,"roles":62,"relations":41}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def wilson(x, n):
    require(0 <= x <= n, "Invalid fraction")
    if not n:
        return None
    z = 1.959963984540054
    p = x/n
    centre = (p+z*z/(2*n))/(1+z*z/n)
    radius = z*sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return [max(0,centre-radius),min(1,centre+radius)]


def mcnemar(b, c):
    """Exact, two-sided binomial probability conditional on the discordant total."""
    require(b>=0 and c>=0, "Negative cell")
    n = b+c
    return min(1., 2*sum(comb(n,k) for k in range(min(b,c)+1))/2**n)


def sign_flip(differences):
    """Exact distribution of the signed sum, with one sign per complete cluster."""
    changes = tuple(differences)
    observed = abs(sum(changes))
    dist = {0:1}
    for d in changes:
        updated = Counter()
        for prev, ways in dist.items():
            updated[prev+d] += ways
            updated[prev-d] += ways
        dist = updated
    require(sum(dist.values())==2**len(changes), "Sign enumeration failed")
    return sum(n for x,n in dist.items() if abs(x)>=observed)/2**len(changes)


def holm(values):
    require(all(0 <= v <= 1 for v in values), "Invalid p-value")
    adjusted = [0.]*len(values)
    last = 0.
    for rank,i in enumerate(sorted(range(len(values)),key=values.__getitem__)):
        last = min(1.,max(last,values[i]*(len(values)-rank)))
        adjusted[i]=last
    return adjusted


def paired(left,right,layer):
    require(left.keys()==right.keys(), "Different sources")
    cells = Counter()
    by_src, by_file = {}, Counter()
    for source, l in left.items():
        r = right[source]
        require(l[layer].keys()==r[layer].keys(),"Different reference IDs")
        d = 0
        for key, a in l[layer].items():
            b = r[layer][key]
            require(type(a)==type(b)==bool,"Only binary outcomes are paired")
            cells[a,b] += 1
            d += int(a)-int(b)
        by_src[source] = d
        by_file[source.split("#",1)[0]] += d
    b, c = cells[True,False], cells[False,True]
    n = sum(cells.values())
    require(sum(by_src.values())==b-c,"Discordant cells disagree")
    return dict(n=n,both=cells[True,True],A_only=b,other_only=c,neither=cells[False,False],
                difference_pp=(b-c)*100/n if n else None,
                p_item=mcnemar(b,c),p_source=sign_flip(by_src.values()),
                p_file=sign_flip(by_file.values()),sources=len(by_src),files=len(by_file),
                sources_won_tied_lost=[sum(v>0 for v in by_src.values()),
                                       sum(v==0 for v in by_src.values()),
                                       sum(v<0 for v in by_src.values())])


def summarize(rows):
    require(all(not r["failed"] or
                not any(any(r[k].values()) for k in LAYERS) for r in rows.values()),
            "Failed source credited")
    metrics = {}
    for key in LAYERS:
        items = [v for row in rows.values() for v in row[key].values()]
        metrics[key] = (sum(items),len(items))
    metrics["schemas"] = (sum(r["schema_ok"] for r in rows.values()),len(rows))
    for name, key in (("among_bound","bound"),("keys","matched"),("other_assigned","nonproperty"),
                      ("other_wrong","nonproperty")):
        num = sum(r["counts"][name] for r in rows.values())
        den = sum(r["counts"][key] for r in rows.values())
        metrics[name] = (num,den)
    summary={name:dict(x=x,n=n,wilson_95=wilson(x,n)) for name,(x,n) in metrics.items()}
    summary["failed"] = sorted(s for s,r in rows.items() if r["failed"])
    summary["counts"] = {k: sum(r["counts"][k] for r in rows.values())
                         for k in next(iter(rows.values()))["counts"]}
    availability = Counter()
    for r in rows.values():
        for k,info in r["retrieval"].items():
            group = info["group"]
            availability[group + ("_correct" if r["columns"][k] else "_lost")]+=1
            if info["chooser_ok"] and not r["columns"][k]:
                availability["removed_or_replaced"]+=1
            if not info["chooser_ok"] and r["columns"][k]:
                availability["added_after_choice"]+=1
    summary["retrieval"] = dict(availability)
    return summary


def conditional_coverage(arms):
    """Cross the two structure policies with binding policies on common offer sets."""
    eligible = {(s,c) for s,t in arms["A"].items() for c in t["columns"]}
    offered = {}
    for key in "AFGE":
        rows = arms[key]
        require({(s,c) for s,t in rows.items() for c in t["retrieval"]} == eligible,
                "Retrieval records are not paired")
        if any(r["failed"] for r in rows.values()):
            return None
        offered[key] = {(s,c) for s,r in rows.items() for c,v in r["retrieval"].items()
                        if v["group"] == "offered"}
    require(offered["A"] == offered["F"] and offered["G"] == offered["E"],
            "Availability differs despite shared structure")
    model, heuristic = offered["A"], offered["E"]
    strata = {"both": model & heuristic, "model_only": model - heuristic,
              "heuristic_only": heuristic - model, "neither": eligible - model - heuristic}
    require(sum(map(len,strata.values())) == len(eligible), "Availability groups overlap")
    return {group: {"n": len(keys),
                    "covered": {arm: sum(arms[arm][s]["columns"][c] for s,c in keys)
                                for arm in "AFGE"}}
            for group, keys in strata.items()}


def compare(arms):
    require(set(arms)==set("ABCDEFG"),"All seven configurations required")
    summary={key:summarize(rows) for key,rows in arms.items()}
    for key,s in summary.items():
        require([s[k]["n"] for k in (*LAYERS,"schemas","other_wrong")]==[215,62,41,19,122],
                "Incomplete denominator for "+key)
        require(s["columns"]["x"] == s["among_bound"]["x"],"Column tally drift")
        require(s["roles"]["x"]==s["keys"]["n"],"Role tally drift")
    tests = {}
    for k in "BCDEFG":
        for layer,n in LAYERS.items():
            row = paired(arms["A"],arms[k],layer)
            require(row["n"]==n and row["files"]==16 and row["sources"]==19,
                    "Unexpected grouping or denominator")
            require(row["A_only"]+row["both"]==summary["A"][layer]["x"]
                    and row["other_only"]+row["both"]==summary[k][layer]["x"],
                    "Marginal success counts differ")
            tests[f"A-{k}/{layer}"]=row
    for method in ("p_item","p_source","p_file"):
        corrected=holm([t[method] for t in tests.values()])
        for row,value in zip(tests.values(),corrected):
            row[method+"_holm18"]=value
    common = sorted(s for s in arms["A"] if not any(arms[k][s]["failed"] for k in "AB"))
    shared = {k:summarize({s:arms[k][s] for s in common}) for k in "AB"} if common else {}
    common_cells = {}
    if common:
        subset = {k:{s:arms[k][s] for s in common} for k in "AB"}
        for layer in LAYERS:
            row = paired(subset["A"], subset["B"], layer)
            common_cells[layer] = {k:row[k] for k in
                                   ("both", "A_only", "other_only", "neither", "n", "sources_won_tied_lost")}
    supports={}
    for k in "AE":
        supports[k]={(s,c) for s,r in arms[k].items() for c,a in r["retrieval"].items()
                     if a["group"]=="offered"}
    both=supports["A"]&supports["E"]
    shared_offers={"n":len(both),"A_only":len(supports["A"]-both),"E_only":len(supports["E"]-both),
                   "neither":215-len(supports["A"]|supports["E"]),
                   **{k:sum(arms[k][s]["columns"][c] for s,c in both) for k in "AE"}}
    return dict(arms=summary,paired=tests,
                common_AB=dict(sources=len(common),excluded=sorted(set(arms["A"])-set(common)),
                               arms=shared, cells=common_cells),
                shared_offers_AE=shared_offers, conditional_coverage=conditional_coverage(arms))


def historical(arms):
    """Reproduce the three September comparisons from the retained paired data."""
    need_arms = {"A", "E", "F"}
    require(set(arms) == need_arms, "Expected archived configurations A, E and F")
    tests = {layer: paired(arms["A"], arms["E"], layer) for layer in LAYERS}
    for layer, result in tests.items():
        require(result["n"] == LAYERS[layer] and result["files"] == 16 and result["sources"] == 19,
                "Incomplete historical comparison")
    return tests


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("items",type=Path,help="The exported items.json")
    parser.add_argument("--september", action="store_true", help="Use the historical A versus E format")
    args=parser.parse_args()
    summarize_run = historical if args.september else compare
    result=summarize_run(json.loads(args.items.read_bytes()))
    print(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True))
