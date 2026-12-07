"""Supply-chain graph analysis with NetworkX (Stage 9, Modules L + M). Deterministic – NOT machine learning.

Nodes: organisations (type, name). Two kinds of directed edges in one ``MultiDiGraph``:
* ``authorized``  – an active supply link seller → buyer (a *potential* trading relationship);
* ``transfer``    – a recorded medicine movement (one edge per shipment: reference, units, cartons, time, leg,
                    optional ``purpose="return"``).
Analyses use the aggregated *observed* DiGraph (one edge per seller→buyer pair, attributes
``transfers`` (count) and ``units`` (sum)):
* in/out degree = number of distinct counterparties; weighted in/out volume = units;
* degree centrality (normalised); betweenness centrality on the UNWEIGHTED graph (hops). Units are never used as
  path lengths (a larger quantity is not a "longer" path); sampled with k=200 when > 400 nodes;
* weakly / strongly connected components; directed simple cycles (bounded length ≤ 6);
* authorized-versus-observed comparison and role-pair rules.
Findings (each lists nodes, edges, shipment references and the rule): ``unauthorized_transfer``,
``unexpected_role_transfer``, ``circular_flow``. A legitimate return (purpose="return" along an authorised
forward link) is reported as such, never as a finding. High centrality alone NEVER creates a finding.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

import networkx as nx

RULE_VERSION = "graph-rules-1.1"   # 1.1: historical authorisation (recorded / unknown)
EXPECTED_ROLES = {("manufacturer", "warehouse"), ("warehouse", "distributor"), ("distributor", "pharmacy")}
RETURN_ROLES = {(b, a) for a, b in EXPECTED_ROLES}


def build(orgs: list[dict], links: list[dict], transfers: list[dict]) -> nx.MultiDiGraph:
    """Stage 10 (Module U): inactive links are remembered (``graph['inactive_links']``) and each transfer may carry
    ``authorization`` – the supply-link reference recorded AT THE TIME of the business operation."""
    g = nx.MultiDiGraph()
    g.graph["inactive_links"] = set()
    for o in orgs:
        g.add_node(o["id"], type=o["type"], name=o.get("name", o["id"]), state=o.get("state"))
    for l_ in links:
        if l_.get("active", True):
            g.add_edge(l_["seller"], l_["buyer"], key=f"link:{l_['id']}", kind="authorized", ref=l_["id"])
        else:
            g.graph["inactive_links"].add((l_["seller"], l_["buyer"]))
    for t in transfers:
        g.add_edge(t["seller"], t["buyer"], key=f"transfer:{t['ref']}", kind="transfer", ref=t["ref"],
                   units=int(t.get("units") or 0), cartons=int(t.get("cartons") or 0), at=t.get("at"),
                   leg=t.get("leg"), purpose=t.get("purpose", "supply"),
                   authorization=(t.get("authorization") or {}).get("linkId"))
    return g


def observed(g: nx.MultiDiGraph) -> nx.DiGraph:
    d = nx.DiGraph()
    d.add_nodes_from(g.nodes(data=True))
    for a, b, k, e in g.edges(keys=True, data=True):
        if e["kind"] != "transfer":
            continue
        if not d.has_edge(a, b):
            d.add_edge(a, b, transfers=0, units=0, refs=[], returns=0, recordedAuth=0)
        x = d[a][b]
        x["transfers"] += 1
        x["recordedAuth"] += 1 if e.get("authorization") else 0
        x["units"] += e["units"]
        x["refs"].append(e["ref"])
        x["returns"] += 1 if e.get("purpose") == "return" else 0
    return d


def authorized_pairs(g: nx.MultiDiGraph) -> set[tuple[str, str]]:
    return {(a, b) for a, b, e in g.edges(data=True) if e["kind"] == "authorized"}


def analyse(g: nx.MultiDiGraph, scope: str = "operational") -> dict:
    d = observed(g)
    auth = authorized_pairs(g)
    n = d.number_of_nodes()
    deg_c = nx.degree_centrality(d) if n > 1 else {x: 0.0 for x in d}
    if n > 400:
        betw = nx.betweenness_centrality(d, k=200, seed=42, normalized=True)
        betw_note = "sampled (k=200, seed 42)"
    else:
        betw = nx.betweenness_centrality(d, normalized=True) if n > 2 else {x: 0.0 for x in d}
        betw_note = "exact"
    metrics = {}
    for x, data in d.nodes(data=True):
        metrics[x] = {"type": data.get("type"), "name": data.get("name"),
                      "inDegree": d.in_degree(x), "outDegree": d.out_degree(x),
                      "unitsIn": int(sum(e["units"] for _, _, e in d.in_edges(x, data=True))),
                      "unitsOut": int(sum(e["units"] for _, _, e in d.out_edges(x, data=True))),
                      "transfersIn": int(sum(e["transfers"] for _, _, e in d.in_edges(x, data=True))),
                      "transfersOut": int(sum(e["transfers"] for _, _, e in d.out_edges(x, data=True))),
                      "degreeCentrality": round(deg_c.get(x, 0.0), 4), "betweenness": round(betw.get(x, 0.0), 4),
                      "authorizedPartners": len({b for a, b in auth if a == x} | {a for a, b in auth if b == x})}
    wcc = [sorted(c) for c in nx.weakly_connected_components(d)]
    scc = [sorted(c) for c in nx.strongly_connected_components(d) if len(c) > 1]
    findings: list[dict] = []
    notes: list[dict] = []
    role = nx.get_node_attributes(d, "type")
    for a, b, e in d.edges(data=True):
        refs = sorted(e["refs"])
        pair = (role.get(a), role.get(b))
        is_return = e["returns"] == e["transfers"] and (b, a) in auth and pair in RETURN_ROLES
        if is_return:
            notes.append({"kind": "legitimate_return", "nodes": [a, b], "edges": [[a, b]], "refs": refs,
                          "text": f"{a} → {b}: {e['transfers']} recorded return(s) along the authorised link "
                                  f"{b} → {a}. Not a finding."})
            continue
        inactive = g.graph.get("inactive_links") or set()
        if (a, b) not in auth and e["recordedAuth"] == e["transfers"]:
            notes.append({"kind": "authorized_at_time", "nodes": [a, b], "edges": [[a, b]], "refs": refs,
                          "text": f"{a} → {b}: every transfer recorded the active supply link that authorised it at "
                                  "the time; the link is not active today. Historical transfers are not accused."})
        elif (a, b) not in auth and (a, b) in inactive:
            notes.append({"kind": "historical_authorization_unknown", "nodes": [a, b], "edges": [[a, b]],
                          "refs": refs,
                          "text": f"{a} → {b}: a supply link exists but is inactive today and these older transfers "
                                  "did not record which link authorised them – historical authorisation unknown, "
                                  "NOT a finding."})
        elif (a, b) not in auth:
            findings.append({"kind": "unauthorized_transfer", "severity": "high", "nodes": [a, b], "edges": [[a, b]],
                             "refs": refs, "units": e["units"],
                             "rule": "observed transfer without an active authorised supply link (seller → buyer)",
                             "text": f"{e['transfers']} transfer(s), {e['units']} units, from {a} ({pair[0]}) to {b} "
                                     f"({pair[1]}) although no active supply link {a} → {b} exists."})
        if pair not in EXPECTED_ROLES:
            findings.append({"kind": "unexpected_role_transfer", "severity": "medium", "nodes": [a, b],
                             "edges": [[a, b]], "refs": refs, "units": e["units"],
                             "rule": "role pair outside manufacturer→warehouse→distributor→pharmacy (returns excepted)",
                             "text": f"A {pair[0]} sent medicines to a {pair[1]} ({a} → {b}), which is not part of "
                                     "the expected forward flow and is not recorded as a return."})
    # Cycles are searched among SUPPLY movements only: documented returns never form a "circular flow".
    supply = nx.DiGraph()
    supply.add_nodes_from(d.nodes)
    supply.add_edges_from((a, b) for a, b, e in d.edges(data=True) if e["transfers"] > e["returns"])
    try:
        cycles = list(nx.simple_cycles(supply, length_bound=6))
    except TypeError:                                   # older NetworkX without length_bound
        cycles = [c for c in nx.simple_cycles(supply) if len(c) <= 6]
    for cyc in cycles[:50]:
        edges = [[cyc[i], cyc[(i + 1) % len(cyc)]] for i in range(len(cyc))]
        refs = sorted(r for a, b in edges for r in d[a][b]["refs"])
        findings.append({"kind": "circular_flow", "severity": "high", "nodes": list(cyc), "edges": edges,
                         "refs": refs, "units": int(sum(d[a][b]["units"] for a, b in edges)),
                         "rule": "directed cycle in the observed transfer graph (length ≤ 6), not explained by "
                                 "returns",
                         "text": "Medicines moved in a closed loop " + " → ".join(cyc + [cyc[0]]) +
                                 ". Unexplained circular flows deserve review."})
    hubs = sorted(metrics.items(), key=lambda kv: kv[1]["degreeCentrality"], reverse=True)[:3]
    for x, m in hubs:
        if m["degreeCentrality"] > 0 and not any(x in f_["nodes"] for f_ in findings):
            notes.append({"kind": "high_connectivity", "nodes": [x], "edges": [], "refs": [],
                          "text": f"{x} ({m['type']}) is among the most connected organisations (degree centrality "
                                  f"{m['degreeCentrality']}); all its observed transfers follow authorised links. "
                                  "High connectivity alone is not suspicious – no finding."})
    for f_ in findings + notes:
        if f_.get("edges") is not None:
            f_["edges"] = [{"from": a, "to": b} for a, b in f_["edges"]]     # Firestore: no nested arrays
    for f_ in findings:
        f_["key"] = f"{f_['kind']}:{'>'.join(f_['nodes'])}"
    return {"scope": scope, "ruleVersion": RULE_VERSION, "computedAt": datetime.now(timezone.utc),
            "counts": {"nodes": d.number_of_nodes(), "authorizedEdges": len(auth),
                       "observedEdges": d.number_of_edges(),
                       "transfers": int(sum(e["transfers"] for _, _, e in d.edges(data=True))),
                       "weaklyConnectedComponents": len(wcc), "nonTrivialStronglyConnected": len(scc)},
            "betweennessMethod": betw_note, "metrics": metrics,
            "weaklyConnected": [{"members": c} for c in wcc], "stronglyConnected": [{"members": c} for c in scc],
            "findings": findings, "notes": notes,
            "edges": [{"from": a, "to": b, "transfers": e["transfers"], "units": e["units"],
                       "authorized": (a, b) in auth, "returns": e["returns"], "refs": sorted(e["refs"])[:20]}
                      for a, b, e in d.edges(data=True)],
            "authorized": [{"from": a, "to": b} for a, b in sorted(auth)]}


# ============================================================================ the research scenario (Module §36)
def research_graph() -> tuple[nx.MultiDiGraph, dict]:
    """Isolated synthetic graph: a normal authorised flow, a highly connected LEGITIMATE distributor, one
    unauthorised relationship, one unexplained circular flow and one legitimate return."""
    orgs = [{"id": "RM1", "type": "manufacturer", "name": "Research Manufacturer 1"},
            {"id": "RW1", "type": "warehouse", "name": "Research Warehouse 1"},
            {"id": "RW2", "type": "warehouse", "name": "Research Warehouse 2"},
            {"id": "RD1", "type": "distributor", "name": "Research Distributor 1 (large, legitimate hub)"},
            {"id": "RD2", "type": "distributor", "name": "Research Distributor 2"},
            {"id": "RD3", "type": "distributor", "name": "Research Distributor 3"}] + \
           [{"id": f"RP{i}", "type": "pharmacy", "name": f"Research Pharmacy {i}"} for i in range(1, 10)]
    links = [("RM1", "RW1"), ("RM1", "RW2"), ("RW1", "RD1"), ("RW1", "RD2"), ("RW2", "RD3")] + \
            [("RD1", f"RP{i}") for i in range(1, 8)] + [("RD2", "RP8"), ("RD3", "RP9"), ("RD2", "RP5")]
    links_ = [{"id": f"L{i + 1}", "seller": a, "buyer": b} for i, (a, b) in enumerate(links)]
    tr = []
    n = 0

    def t(a, b, units, purpose="supply"):
        nonlocal n
        n += 1
        tr.append({"ref": f"RSHP-{n:03d}", "seller": a, "buyer": b, "units": units, "cartons": max(1, units // 100),
                   "purpose": purpose})

    for _ in range(3):
        t("RM1", "RW1", 2000)
    t("RM1", "RW2", 1200)
    for _ in range(4):
        t("RW1", "RD1", 1500)                           # the hub receives a lot – legitimately
    t("RW1", "RD2", 600)
    t("RW2", "RD3", 500)
    for i in range(1, 8):
        for _ in range(2):
            t("RD1", f"RP{i}", 200)                     # hub serves seven pharmacies – all authorised
    t("RD2", "RP8", 150)
    t("RD3", "RP9", 150)
    t("RP2", "RD1", 100, purpose="return")              # legitimate return along RD1 → RP2
    t("RW2", "RP6", 400)                                # UNAUTHORISED: warehouse straight to a pharmacy
    t("RD2", "RP5", 300)                                # authorised …
    t("RP5", "RD3", 280)                                # … but the pharmacy passes it on to another distributor
    t("RD3", "RD2", 270)                                # … which sends it back: circular RD2 → RP5 → RD3 → RD2
    g = build(orgs, links_, tr)
    truth = {"unauthorized": [["RW2", "RP6"], ["RP5", "RD3"], ["RD3", "RD2"]],
             "circular": [["RD2", "RP5", "RD3"]], "legitimateHub": "RD1", "legitimateReturn": ["RP2", "RD1"]}
    return g, truth


# ============================================================================ operational graph from Firestore
def operational_inputs(db) -> tuple[list[dict], list[dict], list[dict]]:
    """Bounded reads of the operational records (organisations, links, shipments, facilities, packages)."""
    orgs = [{"id": s.id, "type": (s.to_dict() or {}).get("type"), "name": (s.to_dict() or {}).get("name"),
             "state": (s.to_dict() or {}).get("stateCode")} for s in db.collection("organizations").stream()]
    fac = {s.id: (s.to_dict() or {}).get("organizationId") for s in db.collection("facilities").stream()}
    links = []
    for s in db.collection("supply_links").stream():
        x = s.to_dict()
        links.append({"id": s.id, "seller": x["sellerOrgId"], "buyer": x["buyerOrgId"], "active": x.get("active", True)})
    units_of = {s.id: int((s.to_dict() or {}).get("initialUnits") or 0)
                for s in db.collection("packages").select(["initialUnits"]).stream()}
    transfers = []
    for s in db.collection("shipments").stream():
        x = s.to_dict()
        a, b = fac.get(x.get("sourceFacilityId")), fac.get(x.get("destinationFacilityId"))
        if not a or not b:
            continue
        ids = x.get("packageIds") or []
        at = x.get("dispatchedAt") or x.get("pickedUpAt")
        transfers.append({"ref": s.id, "seller": a, "buyer": b, "units": sum(units_of.get(p, 0) for p in ids),
                          "cartons": len(ids), "at": at.isoformat() if hasattr(at, "isoformat") else at,
                          "leg": x.get("leg"), "purpose": x.get("purpose", "supply"),
                          "authorization": x.get("supplyAuthorization")})
    return orgs, links, transfers


def group_counts(findings: list[dict]) -> dict:
    out: dict[str, int] = defaultdict(int)
    for f in findings:
        out[f["kind"]] += 1
    return dict(out)
