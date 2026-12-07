"""Regulator reports (Stage 10, Module V): CSV + printable PDF, generated locally (reportlab, free).

Every report states its scope, period, generation time, evidence sources, data coverage and limitations, and the
label "Academic demonstration – not an official CDSCO report". No patient / prescription identifiers,
credentials, private keys, document contents or regulator-only case notes are exported (``investigations.scrub``
removes personal keys; case timelines export only the event kind / time / actor / text the regulator wrote, and the
endpoint is regulator-only).
"""

from __future__ import annotations

import io
from datetime import datetime, timezone

from . import geo
from . import investigations as INV
from . import surveillance as SV

LABEL = "Academic demonstration – fictional data – NOT an official CDSCO or government report."
KINDS = {
    "state_summary": "State-wise surveillance summary",
    "alerts_findings": "Alert and finding summary",
    "compliance": "Organisation compliance summary (demo-compliance-1.0)",
    "investigations": "Investigation status report",
    "investigation_timeline": "Investigation timeline",
    "quality_holds": "Quality-hold summary",
    "blockchain_integrity": "Blockchain integrity summary",
    "inventory_reconciliation": "Inventory reconciliation – recorded loss dispositions (Stage 11)",
}


def _t(v) -> str:
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return "" if v is None else str(v)


def build(kind: str, period: str = "30d", case_id: str | None = None) -> dict:
    from .firebase import db

    if kind not in KINDS:
        raise ValueError("unknown report")
    d = SV.load()
    sources, limits = [], ["Fictional records of the local academic prototype.",
                           f"At most {SV.LIMIT} most recent records per collection are read."]
    if kind == "state_summary":
        layers = {lay: {r["code"]: r for r in SV.operational_map(lay, period, d)["states"]}
                  for lay in ("findings", "ml", "integrity", "documents", "transport", "cases_open", "cases_resolved")}
        comp = {r["code"]: r for r in SV.operational_map("compliance", period, d)["states"]}
        cols = ["state", "name", "organizations", "shipments", "openFindings", "mlAnomalies", "integrity",
                "documentIssues", "transportAlerts", "priorityReviewOrgs", "openCases", "resolvedCases", "heldCartons"]
        rows = [{"state": c, "name": geo.name(c), "organizations": layers["findings"][c]["observedOrganizations"],
                 "shipments": layers["transport"][c]["observedShipments"],
                 "openFindings": layers["findings"][c]["count"], "mlAnomalies": layers["ml"][c]["count"],
                 "integrity": layers["integrity"][c]["count"], "documentIssues": layers["documents"][c]["count"],
                 "transportAlerts": layers["transport"][c]["count"], "priorityReviewOrgs": comp[c]["priorityReview"],
                 "openCases": layers["cases_open"][c]["count"], "resolvedCases": layers["cases_resolved"][c]["count"],
                 "heldCartons": layers["findings"][c]["heldCartons"]}
                for c in geo.CODES + [geo.UNASSIGNED]]
        sources = ["organizations", "facilities", "shipments", "alerts", "surveillance_findings",
                   "compliance_assessments", "investigation_cases", "packages (held)"]
        limits.append("Shipment records count in their source and destination state; national totals elsewhere count "
                      "each record once.")
        coverage = f"{sum(1 for r in rows if r['organizations'])} states / UTs with organisations"
    elif kind == "alerts_findings":
        t = SV.triage({"period": period, "size": 100, "sort": "time"}, d)
        rows = t["items"]
        cols = ["source", "id", "evidenceLabel", "severity", "triageStatus", "organizationIds", "stateCodes",
                "shipmentId", "raisedAt", "caseIds"]
        sources = ["alerts", "surveillance_findings"]
        coverage = f"{t['total']} records ({t['correlatedIncidentGroups']} correlated incident groups); first 100 listed"
        limits.append("Evidence categories are distinct: a statistical anomaly, OCR mismatch or compliance warning is "
                      "not a confirmed violation.")
    elif kind == "compliance":
        latest = SV.latest_compliance(d)
        rows = [{"organization": o, "state": geo.normalize((next((x for x in d["organizations"] if x["id"] == o), {})
                                                            ).get("stateCode")),
                 **{k: c.get(k) for k in ("role", "overallScore", "band", "reliability", "evidenceCoverage",
                                          "priorityReview", "assessedAt", "policyVersion")}} for o, c in sorted(
            latest.items())]
        cols = ["organization", "state", "role", "overallScore", "band", "reliability", "evidenceCoverage",
                "priorityReview", "assessedAt", "policyVersion"]
        sources = ["compliance_assessments"]
        coverage = f"{len(rows)} of {len(d['organizations'])} organisations assessed"
        limits.append("Illustrative academic weights; read every score with its evidence coverage.")
    elif kind == "investigations":
        rows = [{k: c.get(k) for k in ("id", "title", "status", "priority", "createdAt", "latestActivityAt",
                                       "deadlineAt", "organizationIds", "evidenceCategories")} |
                {"assignee": (c.get("assignee") or {}).get("label"),
                 "resolution": (c.get("resolution") or {}).get("outcome")} for c in d["cases"]]
        cols = ["id", "title", "status", "priority", "assignee", "createdAt", "latestActivityAt", "deadlineAt",
                "organizationIds", "evidenceCategories", "resolution"]
        sources = ["investigation_cases"]
        coverage = f"{len(rows)} cases"
    elif kind == "investigation_timeline":
        if not case_id:
            raise ValueError("caseId required")
        evs = sorted((s.to_dict() for s in db().collection("investigation_events").where(
            "caseId", "==", case_id.upper()).limit(500).stream()), key=lambda e: e["at"])
        rows = [{"at": e["at"], "kind": e["kind"], "by": e.get("byLabel"), "visibility": e.get("visibility"),
                 "text": e.get("text"), "refs": e.get("refs")} for e in evs]
        cols = ["at", "kind", "by", "visibility", "text", "refs"]
        sources = ["investigation_events"]
        coverage = f"{len(rows)} events of case {case_id.upper()}"
        limits.append("Regulator-only report; contains regulator notes – do not share with organisations.")
    elif kind == "quality_holds":
        rows = [{"carton": p["id"], "batch": p.get("batchId"), "owner": p.get("ownerOrgId"),
                 "facility": p.get("custodianId"), "holdKind": p.get("holdKind"), "heldAt": p.get("heldAt"),
                 "caseId": p.get("holdCaseId"), "decisions": len(p.get("holdHistory") or [])} for p in d["held"]]
        cols = ["carton", "batch", "owner", "facility", "holdKind", "heldAt", "caseId", "decisions"]
        sources = ["packages (state = held)"]
        coverage = f"{len(rows)} cartons currently on demo quality hold"
        limits.append("A demo hold or release is not a medical or official quality judgement.")
    elif kind == "inventory_reconciliation":
        lost = [x.to_dict() for x in db().collection("packages").where("state", "==", "written_off").limit(SV.LIMIT)
                .stream()]
        rows = []
        for p in sorted(lost, key=lambda x: x["id"]):
            disp = p.get("lossDisposition") or {}
            init, rem = int(p["initialUnits"]), int(p["remainingUnits"])
            disp_units, wo = int(p.get("dispensedUnits") or 0), int(p.get("writtenOffUnits") or 0)
            rows.append({"carton": p["id"], "batch": p.get("batchId"), "shipment": disp.get("shipmentId"),
                         "caseId": disp.get("caseId"), "decisionId": disp.get("decisionId"),
                         "lastKnownCustody": f"{(disp.get('lastKnownCustody') or {}).get('type')} "
                                             f"{(disp.get('lastKnownCustody') or {}).get('id')}",
                         "originalUnits": init, "remainingUnits": rem, "dispensedUnits": disp_units,
                         "writtenOffUnits": wo, "conservationHolds": init == rem + disp_units + wo,
                         "recordedAt": p.get("writtenOffAt")})
        cols = ["carton", "batch", "shipment", "caseId", "decisionId", "lastKnownCustody", "originalUnits",
                "remainingUnits", "dispensedUnits", "writtenOffUnits", "conservationHolds", "recordedAt"]
        sources = ["packages (state = written_off)", "lossDisposition records", "companion reconciliation contract"]
        coverage = f"{len(rows)} carton(s) with an authorised loss disposition"
        limits.append("A loss disposition is an accounting record in fictional data – not a statement that a real "
                      "medicine was lost, stolen or destroyed, and not an official write-off.")
    else:
        snap = db().collection("analytics_snapshots").document("integrity").get()
        v = snap.to_dict() if snap.exists else {}
        alerts = [a for a in d["alerts"] if a.get("category") in ("blockchain_integrity", "blockchain_infrastructure")]
        rows = [{"alert": a["id"], "category": a.get("category"), "status": a.get("status"),
                 "entity": a.get("entityId"), "raisedAt": a.get("raisedAt"), "title": a.get("title")} for a in alerts]
        cols = ["alert", "category", "status", "entity", "raisedAt", "title"]
        sources = ["alerts", "analytics_snapshots/integrity", "ledger_events (via Stage 8 verification)"]
        coverage = (f"Last full verification: {v.get('status', 'none')} at {_t(v.get('checkedAt'))}, "
                    f"{v.get('cartonCount', 0)} cartons")
        limits.append("Infrastructure warnings (chain unavailable) are not misconduct.")
    rows = [INV.scrub(r) for r in rows]
    return {"kind": kind, "title": KINDS[kind], "period": period, "caseId": case_id,
            "generatedAt": datetime.now(timezone.utc), "label": LABEL, "sources": sources, "limitations": limits,
            "coverage": coverage, "columns": cols, "rows": rows}


def as_csv(rep: dict) -> str:
    head = [f"# {rep['title']}", f"# {rep['label']}", f"# Period: {rep['period']}"
            + (f" · case {rep['caseId']}" if rep.get("caseId") else ""),
            f"# Generated: {_t(rep['generatedAt'])}", f"# Sources: {'; '.join(rep['sources'])}",
            f"# Coverage: {rep['coverage']}", f"# Limitations: {' '.join(rep['limitations'])}"]
    rows = [{k: _t(v) if isinstance(v, datetime) else v for k, v in r.items()} for r in rep["rows"]]
    return "\n".join(head) + "\n" + SV.to_csv(rows, rep["columns"])


def as_pdf(rep: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=rep["title"], author="PharmaSentinel AI (demo)")
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("small", fontSize=7, leading=8.5)
    story = [Paragraph(rep["title"], st["Title"]),
             Paragraph(f"<b>{rep['label']}</b>", st["BodyText"]),
             Paragraph(f"Period: {rep['period']}" + (f" · case {rep['caseId']}" if rep.get("caseId") else "") +
                       f" · generated {_t(rep['generatedAt'])}", st["BodyText"]),
             Paragraph(f"Sources: {', '.join(rep['sources'])}", small),
             Paragraph(f"Coverage: {rep['coverage']}", small),
             Paragraph("Limitations: " + " ".join(rep["limitations"]), small), Spacer(1, 4 * mm)]
    data = [rep["columns"]] + [[Paragraph(_t(r.get(c)) if not isinstance(r.get(c), list) else ", ".join(
        map(str, r.get(c))), small) for c in rep["columns"]] for r in rep["rows"][:400]]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102D4F")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, 0), 7),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(t)
    if len(rep["rows"]) > 400:
        story.append(Paragraph(f"… {len(rep['rows']) - 400} more rows in the CSV export.", small))
    doc.build(story)
    return buf.getvalue()
