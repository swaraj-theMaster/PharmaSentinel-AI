"""Stage 7 – synthetic patients, fictional prescriptions, SIMULATED identity confirmation and
medicine dispensing with individual-unit accounting.

Everything here is fictional demo data. No real patient, prescription, medical record or
biometric is ever stored. The app never calculates or recommends a dose: the dosage text
is copied from the synthetic prescription record. Rules: ``docs/DISTRIBUTION_AND_DISPENSING_RULES.md``.

* Patients are visible ONLY to the pharmacy that created/serves them (not to manufacturers,
  warehouses, distributors, drivers). The regulator sees dispensing records with a
  pseudonymous ``patientRef`` – never the patient record.
* One source carton per dispensing transaction (documented restriction); a prescription can
  be served by several transactions until its authorised quantity is used up.
* Conservation per carton: ``initialUnits == remainingUnits + dispensedUnits``.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from . import domain as D
from .errors import ApiError
from .operations import Ctx, _check, _doc_kind, _document_check, eligibility_report, once, require_role
from .records import project

IDENTITY_VALID = timedelta(minutes=30)
MAX_DISPENSE_UNITS = 10_000
PSEUDONYM_SALT = "pharmasentinel-demo-v1"  # demo only – documented, not a secret


def patient_ref(patient_id: str) -> str:
    """Stable, non-personal reference for surveillance views (no name, no ID)."""
    return "PREF-" + hashlib.sha256(f"{PSEUDONYM_SALT}|{patient_id}".encode()).hexdigest()[:10].upper()


def _pharmacy(ctx: Ctx) -> dict:
    v = ctx.actor
    require_role(v, "pharmacy", "work with patient records")
    org = ctx.org(v.organizationId)
    if org is None:
        raise ApiError("forbidden", "No pharmacy organisation is linked to this account.")
    return org


# ===================================================================== patients


def _patient_for(ctx: Ctx, patient_id: str) -> dict:
    org = _pharmacy(ctx)
    p = ctx.get("patients", str(patient_id or "").strip().upper())
    if p is None or p.get("pharmacyOrgId") != org["id"]:
        raise ApiError("not_found", "Patient not found in your pharmacy's demo records.")
    return p


def _rx_json(ctx: Ctx, rx: dict) -> dict:
    out = project("prescriptions", rx)
    out["remainingUnits"] = max(0, int(rx["authorizedUnits"]) - int(rx.get("dispensedUnits") or 0))
    out["productName"] = (ctx.product(rx["productId"]) or {}).get("name")
    out["eligibility"] = rx_state(ctx, rx)
    return out


def rx_state(ctx: Ctx, rx: dict) -> str:
    if rx.get("status") != "active":
        return rx.get("status") or "inactive"
    if rx["validUntil"] <= ctx.now():
        return "expired"
    if int(rx["authorizedUnits"]) - int(rx.get("dispensedUnits") or 0) <= 0:
        return "exhausted"
    return "valid"


def list_patients(ctx: Ctx, q: str | None = None) -> list[dict]:
    org = _pharmacy(ctx)
    rows = [p for p in ctx.data.where("patients", "pharmacyOrgId", "==", org["id"])]
    needle = (q or "").strip().upper()
    if needle:
        rows = [p for p in rows if needle in p["id"].upper() or needle in p["displayName"].upper()
                or any(needle in r.upper() for r in p.get("referralIds") or [])]
    return [project("patients", p) for p in sorted(rows, key=lambda p: p["id"])]


def patient_detail(ctx: Ctx, patient_id: str) -> dict:
    p = _patient_for(ctx, patient_id)
    refs = sorted(ctx.data.where("referrals", "patientId", "==", p["id"]), key=lambda r: r["id"])
    rxs = sorted(ctx.data.where("prescriptions", "patientId", "==", p["id"]), key=lambda r: r["id"])
    dsp = sorted(ctx.data.where("dispensing", "patientId", "==", p["id"]), key=lambda d: d["dispensedAt"], reverse=True)
    return {"patient": project("patients", p), "referrals": [project("referrals", r) for r in refs],
            "prescriptions": [_rx_json(ctx, r) for r in rxs], "dispensing": [project("dispensing", d) for d in dsp],
            "note": "Fictional demo record – not a real person. No medical history or contact details are stored."}


def create_patient(ctx: Ctx, req: dict) -> dict:
    org = _pharmacy(ctx)

    def body():
        name = str(req.get("displayName") or "").strip()
        if not 3 <= len(name) <= 60:
            raise ApiError("validation_failed", "Enter a fictional display name (3–60 characters).",
                           {"displayName": "3–60 characters."})
        issuer = str(req.get("referralIssuer") or "").strip() or "Fictional demo clinic"
        now = ctx.now()
        pid = ctx.data.next_id("PAT", 4)
        rid = ctx.data.next_id("REF", 4)
        ctx.put("referrals", {"id": rid, "patientId": pid, "issuerRef": issuer[:80], "issuedAt": now,
                              "status": "active", "pharmacyOrgId": org["id"], "synthetic": True})
        patient = {"id": pid, "displayName": name if name.endswith("(demo)") else f"{name} (demo)",
                   "pharmacyOrgId": org["id"], "referralIds": [rid], "status": "active", "createdAt": now,
                   "createdBy": ctx.actor.uid, "updatedAt": now, "patientRef": patient_ref(pid), "synthetic": True}
        ctx.put("patients", patient)
        ctx.event(ctx.actor, f"Created fictional patient record {patient['patientRef']} with referral {rid}",
                  "patient", patient["patientRef"], org_ids=[org["id"]])
        return {"patient": project("patients", patient), "referralId": rid}

    return once(ctx, "create_patient", req, body)


def update_patient(ctx: Ctx, req: dict) -> dict:
    """Permitted updates: display name and record status (active / inactive)."""
    def body():
        p = _patient_for(ctx, req.get("patientId"))
        upd = dict(p)
        if req.get("displayName") is not None:
            name = str(req["displayName"]).strip()
            if not 3 <= len(name) <= 60:
                raise ApiError("validation_failed", "3–60 characters.", {"displayName": "3–60 characters."})
            upd["displayName"] = name if name.endswith("(demo)") else f"{name} (demo)"
        if req.get("status") is not None:
            if req["status"] not in ("active", "inactive"):
                raise ApiError("validation_failed", "Status must be active or inactive.", {"status": "active/inactive"})
            upd["status"] = req["status"]
        upd["updatedAt"] = ctx.now()
        ctx.put("patients", upd)
        ctx.event(ctx.actor, f"Updated fictional patient record {p['patientRef']}", "patient", p["patientRef"],
                  org_ids=[p["pharmacyOrgId"]])
        return {"patient": project("patients", upd)}

    return once(ctx, "update_patient", req, body)


# ===================================================================== prescription check


def check_prescription(ctx: Ctx, req: dict) -> dict:
    """Deterministic match against the SYNTHETIC registry. Not a medical or government verification."""
    org = _pharmacy(ctx)
    rid = str(req.get("prescriptionId") or "").strip().upper()
    rx = ctx.get("prescriptions", rid)
    patient = ctx.get("patients", str(req.get("patientId") or "").strip().upper())
    referral_id = str(req.get("referralId") or "").strip().upper()
    product_id = req.get("productId")
    units = req.get("units")
    checks = [_check("rx_exists", "Prescription found in the synthetic registry", rx is not None,
                     f"{rid} found." if rx else f'"{rid}" is not a known demo prescription.')]
    if rx is not None:
        remaining = int(rx["authorizedUnits"]) - int(rx.get("dispensedUnits") or 0)
        checks += [
            _check("pharmacy_scope", "Your pharmacy may use this record",
                   rx.get("pharmacyOrgId") in (None, org["id"]) and (patient or {}).get("pharmacyOrgId") == org["id"],
                   "Record belongs to your pharmacy." if rx.get("pharmacyOrgId") in (None, org["id"])
                   else "This prescription is registered for another pharmacy."),
            _check("patient_match", "Patient matches", bool(patient) and rx["patientId"] == patient["id"],
                   "Same patient." if patient and rx["patientId"] == patient["id"]
                   else "The prescription was issued for a different patient."),
            _check("referral_match", "Referral matches", not referral_id or rx.get("referralId") == referral_id,
                   "Same referral." if not referral_id or rx.get("referralId") == referral_id
                   else f"The prescription belongs to referral {rx.get('referralId')}."),
            _check("product_match", "Medicine matches", not product_id or rx["productId"] == product_id,
                   f"{(ctx.product(rx['productId']) or {}).get('name')}." if not product_id or rx["productId"] == product_id
                   else "The prescription is for a different medicine."),
            _check("status_ok", "Prescription is active", rx.get("status") == "active",
                   "Active." if rx.get("status") == "active" else f"Status: {rx.get('status')}."),
            _check("not_expired", "Prescription is not expired", rx["validUntil"] > ctx.now(),
                   f"Valid until {D.format_date(rx['validUntil'])}." if rx["validUntil"] > ctx.now()
                   else f"Expired on {D.format_date(rx['validUntil'])}."),
            _check("quantity_left", "Authorised quantity remains",
                   remaining > 0 and (units in (None, "") or int(units) <= remaining),
                   f"{D.format_count(max(remaining, 0))} of {D.format_count(int(rx['authorizedUnits']))} units left."),
        ]
    rep = eligibility_report(checks)
    rep["prescription"] = _rx_json(ctx, rx) if rx is not None and rep["checks"][1]["passed"] else None
    rep["note"] = ("Demo record match against a synthetic registry – not a medical, legal or government "
                   "verification. The app never changes or recommends a dose.")
    return rep


# ===================================================================== simulated identity confirmation


def confirm_identity(ctx: Ctx, req: dict) -> dict:
    """SIMULATED fingerprint confirmation: stores only a flag-like event bound to this
    patient + referral + prescription. No sensor, no image, no template, no real match."""
    org = _pharmacy(ctx)

    def body():
        p = _patient_for(ctx, req.get("patientId"))
        if p.get("status") != "active":
            raise ApiError("patient_inactive", "This patient record is inactive.")
        rid = str(req.get("referralId") or "").strip().upper()
        if rid not in (p.get("referralIds") or []):
            raise ApiError("referral_mismatch", "This referral does not belong to the patient.")
        rx = ctx.get("prescriptions", str(req.get("prescriptionId") or "").strip().upper())
        if rx is None:
            raise ApiError("prescription_not_found", "Unknown demo prescription.")
        if rx["patientId"] != p["id"] or rx.get("referralId") != rid:
            raise ApiError("wrong_patient", "This prescription does not belong to this patient and referral.")
        now = ctx.now()
        cid = ctx.data.next_id("IDC", 4)
        rec = {"id": cid, "patientId": p["id"], "referralId": rid, "prescriptionId": rx["id"],
               "pharmacyOrgId": org["id"], "mode": "simulated", "confirmedBy": ctx.actor.uid, "confirmedAt": now,
               "expiresAt": now + IDENTITY_VALID, "usedByDispensingId": None, "usedAt": None}
        ctx.put("identity_confirmations", rec)
        ctx.event(ctx.actor, f"Simulated identity confirmation {cid} for {p['patientRef']} / {rx['id']} "
                             "(no biometric data captured)", "identity_confirmation", cid, org_ids=[org["id"]])
        return {"confirmation": project("identity_confirmations", rec),
                "note": "SIMULATED – no fingerprint was read, stored or matched. Valid for 30 minutes and for this "
                        "patient, referral and prescription only."}

    return once(ctx, "identity_confirmation", req, body)


# ===================================================================== stock + dispensing


def carton_problem(ctx: Ctx, org: dict, p: dict | None, product_id: str | None) -> tuple[str, str] | None:
    """(error code, message) why a carton cannot be dispensed from, or None."""
    if p is None:
        return "not_found", "Carton not found."
    own = {f["id"] for f in ctx.facilities_of(org["id"])}
    if p.get("ownerOrgId") != org["id"] or p.get("custodianType") != "facility" or p.get("custodianId") not in own:
        return "foreign_stock", f"{p['id']} is not received stock of your pharmacy."
    b = ctx.batch(p["batchId"])
    if product_id and b["productId"] != product_id:
        return "wrong_product", f"{p['id']} contains a different medicine."
    if p["state"] == "held":
        return "stock_held", f"{p['id']} is on quality hold and cannot be dispensed."
    if p["state"] == "expired" or D.is_expired_at(b, ctx.now()):
        return "stock_expired", f"{p['id']} is expired (batch {b['batchNumber']})."
    if p["state"] == "dispensed" or int(p["remainingUnits"]) <= 0:
        return "carton_exhausted", f"{p['id']} is empty."
    if p["state"] != "available" or p["id"] in ctx.committed_package_ids():
        return "stock_unavailable", f"{p['id']} is {p['state']} – not available for dispensing."
    return None


def stock_options(ctx: Ctx, product_id: str) -> dict:
    """Pharmacy stock of one product in FEFO order (opened cartons first within the same expiry),
    with the reason why other cartons are excluded."""
    org = _pharmacy(ctx)
    rows, excluded = [], []
    for f in ctx.facilities_of(org["id"]):
        for p in ctx.data.where("packages", "custodianId", "==", f["id"]):
            if p.get("custodianType") != "facility":
                continue
            b = ctx.batch(p["batchId"])
            if b["productId"] != product_id:
                continue
            prob = carton_problem(ctx, org, p, product_id)
            item = {"package": project("packages", p), "batch": project("batches", b),
                    "opened": p["remainingUnits"] < p["initialUnits"]}
            (excluded if prob else rows).append({**item, **({"reason": prob[1], "code": prob[0]} if prob else {})})
    rows.sort(key=lambda x: (x["batch"]["expiresAt"], not x["opened"], x["batch"]["id"], x["package"]["id"]))
    for i, r in enumerate(rows):
        r["recommended"] = i == 0
    return {"productId": product_id, "cartons": rows, "excluded": sorted(excluded, key=lambda x: x["package"]["id"]),
            "availableUnits": sum(r["package"]["remainingUnits"] for r in rows),
            "policy": "FEFO: earliest expiry first; within the same expiry an already opened carton first."}


def _validate(ctx: Ctx, org: dict, req: dict, *, for_commit: bool) -> dict:
    """All server-side checks of a dispensing request. Returns the loaded records."""
    try:
        units = int(req.get("units"))
    except (TypeError, ValueError):
        units = 0
    if units <= 0:
        raise ApiError("validation_failed", "Enter a quantity greater than zero.", {"units": "Greater than zero."})
    if units > MAX_DISPENSE_UNITS:
        raise ApiError("validation_failed", "Quantity too large for the demo.", {"units": "Too large."})
    p = _patient_for(ctx, req.get("patientId"))
    if p.get("status") != "active":
        raise ApiError("patient_inactive", "This patient record is inactive.")
    rid = str(req.get("referralId") or "").strip().upper()
    if rid not in (p.get("referralIds") or []):
        raise ApiError("referral_mismatch", "This referral does not belong to the patient.")
    rx = ctx.get("prescriptions", str(req.get("prescriptionId") or "").strip().upper())
    if rx is None:
        raise ApiError("prescription_not_found", "Unknown demo prescription.")
    if rx.get("pharmacyOrgId") not in (None, org["id"]):
        raise ApiError("forbidden", "This prescription is registered for another pharmacy.")
    if rx["patientId"] != p["id"] or rx.get("referralId") != rid:
        raise ApiError("wrong_patient", "This prescription belongs to a different patient or referral.")
    if rx.get("status") != "active":
        raise ApiError("prescription_ineligible", f"The prescription is {rx.get('status')}.")
    if rx["validUntil"] <= ctx.now():
        raise ApiError("prescription_expired", f"The prescription expired on {D.format_date(rx['validUntil'])}.")
    remaining_rx = int(rx["authorizedUnits"]) - int(rx.get("dispensedUnits") or 0)
    if remaining_rx <= 0:
        raise ApiError("prescription_exhausted", "The authorised quantity of this prescription is used up.")
    if units > remaining_rx:
        raise ApiError("exceeds_prescription",
                       f"Only {D.format_count(remaining_rx)} more units are authorised on {rx['id']}.",
                       {"units": f"At most {D.format_count(remaining_rx)}."})
    pkg = ctx.package(str(req.get("packageId") or "").strip().upper())
    prob = carton_problem(ctx, org, pkg, rx["productId"])
    if prob:
        raise ApiError(*prob)
    if units > int(pkg["remainingUnits"]):
        raise ApiError("insufficient_stock",
                       f"{pkg['id']} has only {D.format_count(pkg['remainingUnits'])} units left. Dispense that "
                       "amount and continue with another carton in a second transaction.",
                       {"units": f"At most {D.format_count(pkg['remainingUnits'])} from this carton."})
    idc = ctx.get("identity_confirmations", str(req.get("identityConfirmationId") or "").strip().upper())
    if for_commit or req.get("identityConfirmationId"):
        if idc is None:
            raise ApiError("identity_required", "Complete the simulated identity confirmation first.")
        if (idc.get("pharmacyOrgId") != org["id"] or idc["patientId"] != p["id"] or idc["referralId"] != rid
                or idc["prescriptionId"] != rx["id"]):
            raise ApiError("identity_mismatch", "The identity confirmation was made for a different patient, "
                                                "referral or prescription. Confirm again for this one.")
        if idc.get("usedByDispensingId"):
            raise ApiError("identity_already_used", "This confirmation was already used for a dispensing. "
                                                    "Confirm again for a new transaction.")
        if idc["expiresAt"] <= ctx.now():
            raise ApiError("identity_expired", "The simulated confirmation is older than 30 minutes. Confirm again.")
    return {"units": units, "patient": p, "referralId": rid, "rx": rx, "remainingRx": remaining_rx,
            "package": pkg, "identity": idc}


def pharmacy_eligibility(ctx: Ctx, org: dict) -> dict:
    docs = sorted(ctx.data.where("documents", "ownerId", "==", org["id"]), key=lambda d: d["id"])
    return eligibility_report([
        _check("organization_active", "Pharmacy account is active", org.get("status") == "active",
               f"{org['name']} · {D.STATUS_LABELS.get(org.get('status'), org.get('status'))}"),
        _document_check("licence_on_file", "Retail drug licence on file",
                        [d for d in docs if "licence" in _doc_kind(d) or "license" in _doc_kind(d)], ctx.today),
    ])


def preview_dispensing(ctx: Ctx, req: dict) -> dict:
    org = _pharmacy(ctx)
    elig = pharmacy_eligibility(ctx, org)
    v = _validate(ctx, org, req, for_commit=False)
    pkg, rx, b = v["package"], v["rx"], ctx.batch(v["package"]["batchId"])
    return {"eligibility": elig, "patient": project("patients", v["patient"]), "prescription": _rx_json(ctx, rx),
            "package": project("packages", pkg), "batch": project("batches", b),
            "product": project("products", ctx.product(b["productId"])), "units": v["units"],
            "cartonUnitsAfter": pkg["remainingUnits"] - v["units"], "prescriptionUnitsAfter": v["remainingRx"] - v["units"],
            "identityConfirmed": v["identity"] is not None, "dosageText": rx.get("dosageText"),
            "canConfirm": elig["eligible"] and v["identity"] is not None}


def pharmacy_org_for_job(ctx: Ctx) -> str:
    return ctx.actor.organizationId or "unknown"


def dispense(ctx: Ctx, req: dict) -> dict:
    """ONE transaction: record, carton units, prescription allowance, identity use, audit."""
    org = _pharmacy(ctx)

    def body():
        elig = pharmacy_eligibility(ctx, org)
        if not elig["eligible"]:
            first = next(c for c in elig["checks"] if not c["passed"])
            raise ApiError("pharmacy_not_eligible", f"{first['label']}: {first['detail']}")
        v = _validate(ctx, org, req, for_commit=True)
        units, pkg, rx, idc, p = v["units"], v["package"], v["rx"], v["identity"], v["patient"]
        b = ctx.batch(pkg["batchId"])
        now = ctx.now()
        did = ctx.data.next_id("DSP", 2)
        left = int(pkg["remainingUnits"]) - units
        # Stage 8: a random reference – never derived from prescription / patient data.
        ref = "DREF-" + secrets.token_hex(8).upper()
        rec = {"id": did, "pharmacyOrgId": org["id"], "batchId": b["id"], "productId": b["productId"], "units": units,
               "dispensedAt": now, "prescriptionRef": rx["id"], "identityMode": "simulated", "packageId": pkg["id"],
               "patientId": p["id"], "patientRef": p["patientRef"], "referralId": v["referralId"],
               "prescriptionId": rx["id"], "identityConfirmationId": idc["id"], "dispensingRef": ref,
               "dispensedBy": ctx.actor.uid, "remainingCartonUnits": left,
               "remainingPrescriptionUnits": v["remainingRx"] - units, "dosageText": rx.get("dosageText"),
               "ledgerStatus": "not_integrated", "ledgerTxRef": None}
        ctx.put("dispensing", rec)
        upd_p = {**pkg, "remainingUnits": left,
                 "dispensedUnits": int(pkg.get("dispensedUnits") or (pkg["initialUnits"] - pkg["remainingUnits"])) + units,
                 "openedAt": pkg.get("openedAt") or now}
        if left == 0:
            upd_p.update({"state": "dispensed", "exhaustedAt": now})
        ctx.put("packages", upd_p)
        ctx.put("prescriptions", {**rx, "dispensedUnits": int(rx.get("dispensedUnits") or 0) + units, "updatedAt": now})
        ctx.put("identity_confirmations", {**idc, "usedByDispensingId": did, "usedAt": now})
        audit_id = ctx.event(ctx.actor, f"Dispensed {D.format_count(units)} units of {(ctx.product(b['productId']) or {}).get('name')} "
                             f"from {pkg['id']} ({b['id']}) on {rx['id']} for {p['patientRef']} – {ref} "
                             "(simulated identity check)", "dispensing", did, org_ids=[org["id"]])
        from .chain import events as L

        L.record_dispensing(ctx, rec, pkg, upd_p, pkg["custodianId"], audit_id)
        if left == 0:
            ctx.notify_org(org["id"], f"Carton {pkg['id']} is now empty (all {pkg['initialUnits']} units accounted for).",
                           "/pharmacy/inventory")
        from . import jobs as J

        J.add_in_txn(ctx, "pharmacy_week", f"{pharmacy_org_for_job(ctx)}@{ctx.now().date().isoformat()}", "dispensing")
        return {"dispensing": project("dispensing", rec), "package": project("packages", upd_p),
                "prescription": _rx_json(ctx, {**rx, "dispensedUnits": int(rx.get("dispensedUnits") or 0) + units})}

    return once(ctx, "dispense", req, body)


def dispensing_history(ctx: Ctx) -> list[dict]:
    """Pharmacy: own records (with patient IDs). Regulator: all, pseudonymous only."""
    v = ctx.actor
    if v.role not in ("pharmacy", "regulator"):
        raise ApiError("forbidden", "Dispensing records are visible to the pharmacy and the regulator only.")
    rows = [d for d in ctx.data.all("dispensing") if v.is_regulator or d["pharmacyOrgId"] == v.organizationId]
    rows.sort(key=lambda d: (d["dispensedAt"], d["id"]), reverse=True)
    out = []
    for d in rows:
        x = project("dispensing", d)
        if v.is_regulator:
            x["patientId"] = None
            x["referralId"] = None
        out.append(x)
    return out
