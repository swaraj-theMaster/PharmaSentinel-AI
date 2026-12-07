# Supply-link authorisation rules (Stage 11, Modules G and H) – `demo-supply-link-1.0`

Code: `backend/app/admin.py` (trading relationships), page *Trading partners* (organisations) and *Trading
relationships* (regulator), API `/supply-links…` (`DATA_API_CONTRACTS.md` §18).

## 1. Supported relationships

Only the forward chain: **manufacturer → warehouse**, **warehouse → distributor**, **distributor → pharmacy**. Any
other pair is refused (`invalid_role_pair`). A link is directional: seller → buyer.

## 2. Activation workflow

```text
requested ──(counterparty accepts)──► counterparty_accepted ──(regulator authorises)──► authorized → link active
    │                         │                                   └──(regulator rejects)──► rejected
    ├──(counterparty declines, reason)──► declined
    └──(requester withdraws)──► withdrawn          (also possible while waiting for the regulator)
```

* Either side of an allowed pair may request; the **other** organisation is the counterparty.
* Only the counterparty can accept or decline (the requester → 403). The regulator **cannot** authorise before the
  counterparty agreed (`counterparty_agreement_required`); an organisation cannot authorise (403).
* Duplicates are refused: an active link (`duplicate_link`) or an open request for the same pair
  (`duplicate_request`). Both organisations must be approved (`active`).
* Every transition is server-authorised, idempotent, audited and notified (in-app only).

## 3. Link record and history

`supply_links/{seller}__{buyer}`: `active`, `version`, `requestId`, `requestedByOrgId`, `agreedAt`, `authorizedAt`,
`authorizedBy`, `effectiveAt`, `deactivatedAt`, `deactivatedBy`, `deactivationReason`, `openOrdersAtDeactivation`,
`origin` (`seeded` / `stage11_workflow`), `policy` and `history[]` (one entry per version: request, agreement,
authorisation, active from / until, deactivation reason). Requests: `supply_link_requests/SLR-0001` with their own
`history[]`. The six seeded links stay exactly as they were (`origin` seeded, no version) until they change.

## 4. Deactivation

* The two organisations or the regulator can deactivate an active link, with a reason.
* **Effect:** new purchase requests and new dispatches between the two are refused (`unauthorized_supplier` /
  no destination), because ordering and dispatch already require an active link.
* **Kept:** orders accepted before, their reservations, allocations, shipments and trucks on the road continue –
  nothing is cancelled or stranded automatically. The open orders at the time are listed on the link
  (`openOrdersAtDeactivation`). Their `supplyAuthorization` (recorded inside the creating transaction since Stage 10)
  remains valid evidence that they were authorised at the time.
* Re-activation uses the normal workflow; the link gets a new `version` and the earlier one stays in `history`.

## 5. Network analysis

`graph-rules-1.1` (Stage 10) keeps distinguishing: transfers that recorded the authorising link
(`authorized_at_time`, not a finding), older transfers on a link that is inactive today without a recorded
authorisation (`historical_authorization_unknown`, not a finding) and transfers without any link
(`unauthorized_transfer`, a finding). Deactivating a link therefore never turns historical, authorised business into
a finding.

## 6. Tests and demonstration

`test_stage11_api.py::test_supply_link_workflow_and_deactivation` (invalid pair, duplicates, roles, counterparty
agreement, regulator authorisation, deactivation keeps accepted orders and blocks new ones, version history) and
Flutter `stage11_test.dart`. Demonstration: the M → W link of the new organisations was requested, accepted and
authorised in three browsers (`docs/research/stage11/NEW_USER_DEMONSTRATION.md`).
