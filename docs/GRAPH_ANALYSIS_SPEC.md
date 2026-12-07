# Supply-chain graph analysis (Stage 9, updated Stage 10) – rule version `graph-rules-1.1`

The regulator's **Network graph** page shows the supply network as a graph built with **NetworkX 3.7**.
The rules on this page are **deterministic** (no machine learning). A graph finding asks a human to
review something; it is never proof of misconduct, and a large, highly connected organisation is never
suspicious just for being large.

Code: `backend/analytics/graph.py`. API: `GET /intel/graph?scope=operational|research`,
`POST /intel/graph/recompute` (regulator only). UI: `frontend/lib/features/intel/intel_views.dart`
(`NetworkGraphView`).

## 1. Graph model

* **Nodes** are organisations, with their type (manufacturer, warehouse, distributor, pharmacy), name and
  state.
* **Directed edges** live in one `MultiDiGraph`:
  * `authorized`: an active supply link seller → buyer (from `supply_links`, a *permitted* relationship);
  * `transfer`: one edge per recorded shipment (seller organisation → buyer organisation, found through the
    source and destination facilities), with the shipment ID, units (the sum of the cartons' initial
    units), cartons, time, leg and `purpose` (`supply` or `return`).
* For the analysis, transfers are aggregated into the **observed graph**, a `DiGraph` with one edge per
  seller → buyer pair holding the number of transfers, the total units, the shipment references and the
  number of returns.

Operational inputs are read with bounded reads of `organizations`, `facilities`, `supply_links`,
`shipments` and `packages` (initial units only). The result is cached in `analytics_snapshots/graph` with
its computation time. It is recomputed after each delivery confirmation (background) or with
**Recompute**.

## 2. Metrics (per organisation)

| Metric | Definition |
|---|---|
| in-degree / out-degree | number of distinct counterparties receiving from / sending to |
| units in / out, transfers in / out | sums over observed edges |
| degree centrality | NetworkX `degree_centrality` (normalised) |
| betweenness centrality | NetworkX `betweenness_centrality` on the **unweighted** observed graph (hops). Units are never used as path lengths, because a larger quantity is not a "longer" path. Exact up to 400 nodes; above that it is sampled with `k=200, seed=42`, and the method is reported |
| authorised partners | distinct organisations linked by an active supply link |
| components | weakly connected components; strongly connected components with more than one member |

## 3. Rules (findings)

| Finding | Rule | Severity |
|---|---|---|
| `unauthorized_transfer` | an observed seller → buyer transfer **without an active authorised supply link** seller → buyer | high |
| `unexpected_role_transfer` | the role pair is outside manufacturer → warehouse → distributor → pharmacy, and the transfer is not a documented return | medium |
| `circular_flow` | a directed cycle (length ≤ 6) among **supply** movements, i.e. medicines moving in a closed loop | high |

Every finding lists its nodes, edges, shipment references, units and the rule text. Graph findings are
stored as `surveillance_findings` (category `graph_flow`) with a deterministic ID, so repeated
recomputation never duplicates them, plus a deduplicated regulator alert.

**Notes (never findings):**
* `legitimate_return`: all transfers on the edge are marked `purpose = "return"`, they run against an
  authorised forward link (buyer → seller), and the role pair is a reversed forward pair. Returns are left
  out of the cycle search, so a return never forms a "circular flow". An earlier version found a
  return-based cycle depending on node order; this was found in testing and fixed.
* `high_connectivity`: the three most connected organisations that have no finding are noted as
  "highly connected; all observed transfers follow authorised links; not suspicious".

## 3a. Stage 10: historical authorisation (`graph-rules-1.1`, Module U)

Stage 9 compared every historical transfer with the supply links that are active **today**. If a link was later
deactivated, older legitimate transfers would have looked unauthorised. Rule version 1.1 changes this:

* Orders, dispatch shipments and allocation shipments now record `supplyAuthorization` **inside their creating
  transaction**: the active link that authorised them (`linkId`, seller, buyer, `basis =
  active_supply_link_at_operation`, `checkedAt`, `version = auth-1`), or `null` when none existed.
* The graph also loads **inactive** links (`graph["inactive_links"]`), and each transfer carries its recorded
  authorisation.
* For a seller → buyer pair without an active link today:

| Situation | Result |
|---|---|
| every transfer recorded the link that authorised it at the time | note `authorized_at_time`, **not a finding** |
| a link exists but is inactive, and the (older, pre-Stage-10) transfers recorded nothing | note `historical_authorization_unknown`, **not a finding** |
| no link at all (active or inactive) | finding `unauthorized_transfer` (as before) |

Historical records were not rewritten: transfers made before Stage 10 simply have no recorded authorisation.
Unit tests cover all three cases.

## 4. Research scenario (isolated, labelled)

`research_graph()` builds a separate synthetic graph that is **never mixed with operational data** and is
labelled "Isolated synthetic research graph – not operational data". It contains 15 organisations
(RM1, RW1–2, RD1–3, RP1–9), 15 authorised links and 31 transfers, including:

| Planted situation | Expected result | Measured result |
|---|---|---|
| normal flow RM1 → RW1 → RD1 → RP1…RP7 | nothing | nothing |
| RD1 is a large, legitimate hub (7 pharmacies) | note only | `high_connectivity` note, **no finding** |
| RW2 → RP6 without a supply link (a warehouse selling to a pharmacy) | unauthorised + unexpected role | both found |
| RD2 → RP5 → RD3 → RD2 (closed loop) | circular flow + the unauthorised edges in it | `circular_flow` RP5→RD3→RD2, unauthorised RP5→RD3 and RD3→RD2 (+ unexpected role) |
| RP2 → RD1 marked as a return against the authorised RD1 → RP2 | legitimate return | `legitimate_return` note, **no finding** |

All planted situations were found and nothing else was flagged: **7 findings and 2 notes, 0 false
findings** (`docs/research/stage9/graph/research_graph_result.json`). Compute time: 6 ms.

## 5. Measured on the full synthetic dataset and on the development data

* Full synthetic dataset (150 organisations, 276 links, 3,000 transfers, 211 observed edges): **0.15 s**,
  1.8 MB peak Python memory, **0 findings**. This is correct, because the generator routes every transfer
  through an authorised link (`full_dataset_graph_benchmark.json`).
* Development data (1 Dec 2026): 9 organisations, 6 authorised links, 3 observed edges, 22 transfers,
  **0 findings**, 3 `high_connectivity` notes. A recompute via the API took 1.7 s, mostly Firestore reads.

## 6. UI

* **Operational** / **Research scenario** switch, organisation search, filters by role.
* The canvas draws roles in four columns (manufacturer → pharmacy). Node size reflects degree centrality.
  Teal lines are observed transfers (thicker = more units); dashed grey lines are authorised links without
  a recorded transfer; red marks edges that belong to a finding. Arrows show direction. The 60 most
  connected organisations are drawn when there are more.
* Zoom uses the **+ / − / reset buttons**, and dragging pans. Mouse-wheel zoom was switched off after the
  Chrome check showed that scrolling the page over the graph zoomed the graph instead.
* Tapping a node shows its metrics and its incoming and outgoing transfers with shipment references.
* Lists of findings and notes, each with the rule and references.

## 7. Limitations

* The rules see only recorded shipments. Movements outside the system are invisible.
* Authorisation is the presence of an active supply link at analysis time. Link history is not
  reconstructed.
* Cycle search is bounded (length ≤ 6, first 50 cycles).
* The research scenario is designed by the author; it demonstrates that the rules work, not that real
  diversion would look like this.
